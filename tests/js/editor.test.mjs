// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/spore_studio/editor.js, part 1 (lines 1-3965): boot on the real
// editor.html with a fake /api/spore-studio backend, notices and request errors, history,
// element tree helpers, element defaults, formatters, stage previews and the first block of
// inspector sections. Parts 2 and 3 cover the rest of the file.

import test from "node:test";
import assert from "node:assert/strict";
import { fire, plain, settle } from "./helpers/env.mjs";
import { bootEditor, blankModel, ELEMENT_TYPES, API, control, field, prop, buttonByText, setValue, sectionByTitle } from "./helpers/editor_env.mjs";

async function blank(extra = {}, opts = {}) {
    return bootEditor(Object.assign({ template: "zz", models: { zz: blankModel("zz", extra) } }, opts));
}

/* ------------------------------------------------------------------ boot */

test("boots, loads the registries and opens the requested template", async () => {
    const s = await bootEditor({ template: "giveaway" });
    const urls = s.fetch.calls.map((c) => c.url);
    for (const u of ["/api/spore-studio/events", "/api/spore-studio/data-sources", "/api/spore-studio/control-actions", "/api/spore-studio/fonts", "/api/spore-studio/data-catalog", "/api/spore-studio/templates", "/api/spore-studio/model/giveaway"]) {
        assert.ok(urls.includes(u), u);
    }
    assert.equal(s.E.state.model.template_name, "giveaway");
    assert.ok(s.E.state.registry.events.length > 10);
    assert.ok(s.$$(".ss-element").length > 0, "canvas rendered");
    assert.equal(s.$("#ss-template-select").value, "giveaway");
    assert.equal(s.win.sporeState, s.E.state);
});

test("every fixture model loads and every element's inspector renders", async () => {
    for (const name of Object.keys(API.models)) {
        const s = await bootEditor({ template: name });
        assert.equal(s.E.state.model.template_name, name);
        for (const el of s.E.state.model.elements) {
            s.select(el.id);
            assert.ok(s.$("#ss-properties-host, #ss-pane-properties").textContent.length > 0, name + ":" + el.id);
        }
        for (const tab of s.$$(".ss-tab")) { tab.click(); }
    }
});

test("every block type can be added and inspected", async () => {
    const s = await blank();
    for (const type of ELEMENT_TYPES) {
        const el = await s.add(type);
        assert.ok(el, type);
        assert.equal(el.type, type);
        assert.ok(el.category && el.category !== "Elements", "a layer group named after its type: " + type);
        assert.ok(s.$('.ss-element[data-spore-id="' + el.id + '"]'), "drawn: " + type);
    }
    assert.equal(s.E.state.model.elements.length, ELEMENT_TYPES.length);
    assert.equal(s.E.state.model.elements.find((e) => e.type === "text").category, "Text");
    assert.equal(s.E.state.model.elements.find((e) => e.type === "progress_bar").category, "Progress bar");
    for (const el of s.E.state.model.elements) {
        s.select(el.id);
        for (const tab of s.$$(".ss-tab")) { tab.click(); }
    }
    assert.equal(s.E.state.dirty, true);
});

test("a missing requested template opens the first one and says why", async () => {
    const s = await bootEditor({ url: "http://127.0.0.1:5000/spore-studio?template=nope" });
    assert.match(s.toast(), /Couldn't find “nope”/);
    assert.ok(s.E.state.model);
});

test("no templates shows the empty state; registry failures warn once", async () => {
    const s = await bootEditor({ templates: { spore_templates: [], legacy_templates: [] }, routes: [["/api/spore-studio/fonts", { status: 500, body: { error: "x" } }]] });
    assert.equal(s.$("#ss-load-state").textContent, "No templates yet: pick a starter below.");
    assert.match(s.toast(), /Some Spore Studio lists didn't load/);
    assert.deepEqual(plain(s.E.state.defaultFonts), []);
});

test("a failing template list leaves a lasting pill with Retry", async () => {
    const s = await bootEditor({ routes: [["/api/spore-studio/templates", new Error("down")]] });
    assert.match(s.toast(), /Couldn't load the template list/);
    assert.match(s.toast(), /the list is empty/, "nothing was listed before, so it isn't 'out of date'");
    const pill = s.$("#ss-load-state");
    assert.match(pill.textContent, /Couldn't load templates/);
    assert.ok(pill.classList.contains("is-error") && pill.classList.contains("has-action"));
    assert.equal(s.E.state.model, null);
    assert.equal(s.$("#ss-btn-save").disabled, true, "nothing to save without a template");
    s.clock.tick(60000); // still there later
    assert.match(s.$("#ss-load-state").textContent, /Couldn't load templates/);
    // the server is back: Retry fills the list and opens a template
    s.fetch.on("/api/spore-studio/templates", { spore_templates: ["giveaway"], legacy_templates: [] });
    buttonByText(pill, "Retry").click();
    await settle(30);
    assert.equal(s.E.state.model.template_name, "giveaway");
    assert.equal(s.$("#ss-load-state").textContent, "");
    assert.equal(s.$("#ss-btn-save").disabled, false);
    // a later failure while the list is filled says it may be out of date
    s.fetch.on("/api/spore-studio/templates", { status: 500, body: { error: "x" } });
    s.clock.tick(60000);
    await s.E.refreshTemplateList().catch(() => {});
    assert.match(s.toast(), /may be out of date/);
});

/* ------------------------------------------------------------------ notices and requests */

test("normalizeNoticeType maps app levels", async () => {
    const { E } = await blank();
    assert.deepEqual(["positive", "negative", "ERROR", "warning", "success", "weird", undefined].map(E.normalizeNoticeType),
        ["success", "error", "error", "warning", "success", "info", "info"]);
});

test("local notices: text, tone, dedupe and auto-hide", async () => {
    const s = await blank();
    const toast = s.$("#ss-toast");
    s.E.notify({ type: "warning", title: "T", message: "M", hint: "H", dedupe: "k" });
    assert.equal(toast.textContent, "T — M H");
    assert.equal(toast.querySelector("strong.ss-toast__title").textContent, "T", "the title stands out");
    assert.equal(toast.style.borderColor, "var(--ss-warn)");
    s.E.notify({ type: "error", title: "Again", dedupe: "k" });
    assert.equal(toast.textContent, "T — M H", "deduped within 30s");
    s.clock.tick(7000);
    assert.ok(!toast.classList.contains("visible"));
    s.E.notify({ type: "success", title: "Saved" });
    assert.ok(toast.classList.contains("ss-toast--success"));
    s.E.notify({ type: "error", message: "only message" });
    assert.ok(toast.classList.contains("ss-toast--error"));
    s.E.notify({});
    s.E.notify(null);
    assert.equal(toast.textContent, "only message");
    toast.remove();
    s.E.showLocalNotice({ title: "x" });
});

test("inside the app, notices are posted to Mycelian and fall back locally when that fails", async () => {
    const s = await bootEditor({ template: "giveaway", extra: { top: {} }, routes: [["/api/spore-studio/notify", { ok: true }]] });
    assert.equal(s.E.EMBEDDED_IN_APP, true);
    s.E.notify({ type: "error", title: "T", message: "M", hint: "H", details: "D", template: "giveaway", dedupe: "k", source: "src" });
    await settle();
    const post = s.fetch.calls.filter((c) => c.url === "/api/spore-studio/notify").at(-1);
    assert.deepEqual(JSON.parse(post.body), { type: "error", title: "T", message: "M", source: "src", hint: "H", details: "D", template: "giveaway", dedupe: "k" });
    s.fetch.on("/api/spore-studio/notify", { status: 500, body: {} });
    s.E.notify({ title: "fallback" });
    await settle();
    assert.equal(s.toast(), "fallback");
    s.fetch.on("/api/spore-studio/notify", new Error("down"));
    s.E.notify({ title: "fallback2" });
    await settle();
    assert.equal(s.toast(), "fallback2");
    s.win.fetch = () => { throw new Error("sync"); };
    s.E.notify({ title: "fallback3" });
    assert.equal(s.toast(), "fallback3");
    const ext = await bootEditor({ template: "giveaway", url: "http://127.0.0.1:5000/spore-studio?external=1", extra: { top: {} } });
    assert.equal(ext.E.EMBEDDED_IN_APP, false);
});

test("requestDetails, requestError, errorDetails and fetchJson", async () => {
    const s = await blank();
    const E = s.E;
    assert.equal(E.requestDetails({ status: 404, data: { error: "nope" } }, "GET /x"), "GET /x | HTTP 404 | nope");
    assert.equal(E.requestDetails(null, ""), "");
    const e4 = E.requestError({ status: 400, data: { error: "Bad name" } }, "POST /save");
    assert.deepEqual([e4.message, e4.status, e4.userText, e4.details], ["Bad name", 400, "Bad name", "POST /save | HTTP 400 | Bad name"]);
    const e5 = E.requestError({ status: 500, data: { error: "Traceback" } });
    assert.equal(e5.userText, "");
    const e0 = E.requestError(null);
    assert.deepEqual([e0.message, e0.status], ["Request failed (?)", 0]);
    assert.equal(E.errorDetails(e4, "x"), "POST /save | HTTP 400 | Bad name");
    assert.equal(E.errorDetails(new Error("boom"), "GET /y"), "GET /y | boom");
    assert.equal(E.errorDetails(null, "GET /y"), "GET /y");
    s.fetch.on("/json", { a: 1 }).on("/html", { status: 502, text: "<html>" });
    assert.deepEqual(plain(await E.fetchJson("/json")), { ok: true, status: 200, data: { a: 1 } });
    assert.deepEqual(plain(await E.fetchJson("/html")), { ok: false, status: 502, data: {} });
});

test("load state pill and dirty indicator", async () => {
    const s = await blank();
    s.E.setLoadState("Loading…");
    const pill = s.$("#ss-load-state");
    assert.equal(pill.textContent, "Loading…");
    s.E.setLoadState("Legacy", "warn");
    assert.ok(pill.classList.contains("is-warn"));
    assert.match(pill.title, /not made in Spore Studio/);
    s.E.setLoadState("Failed", "error");
    assert.ok(pill.classList.contains("is-error"));
    assert.equal(pill.title, "Failed", "full text in the tooltip when the pill is cut short");
    s.E.setLoadState();
    assert.equal(pill.textContent, "");
    pill.remove();
    s.$("#ss-dirty-indicator").remove();
    s.E.setLoadState("x");
    const rev = s.E.state.revision || 0;
    s.E.setDirty(true);
    assert.equal(s.E.state.revision, rev + 1);
    s.E.setDirty(false);
    assert.equal(s.E.state.dirty, false);
});

/* ------------------------------------------------------------------ small helpers */

test("uuid, deepClone, text decoration and bold weights", async () => {
    const { E } = await blank();
    assert.match(E.uuid(), /^ss-[a-z0-9]{4,12}$/);
    const o = { a: [1, { b: 2 }] };
    const c = E.deepClone(o);
    assert.notEqual(c, o);
    assert.deepEqual(plain(c), o);
    assert.equal(E.composeTextDecoration(null), "");
    assert.equal(E.composeTextDecoration({ text_underline: true, text_strikethrough: true }), "underline line-through");
    assert.deepEqual(["bold", "BOLDER", "600", 700, "400", "", null, "x"].map(E.isFontWeightBold), [true, true, true, true, false, false, false, false]);
    assert.equal(E.pad2(3), "03");
    assert.equal(E.pad2(12), "12");
});

test("inspector width is clamped, stored and restored", async () => {
    const s = await blank({}, { localStorage: { "spore-studio-inspector-width": "999" } });
    assert.equal(s.doc.documentElement.style.getPropertyValue("--ss-inspector-width"), "560px");
    assert.equal(s.E.applyInspectorWidth(10), 240);
    assert.equal(s.win.localStorage.getItem("spore-studio-inspector-width"), "240");
    s.win.localStorage.setItem("spore-studio-inspector-width", "abc");
    s.E.restoreInspectorWidth();
    assert.equal(s.doc.documentElement.style.getPropertyValue("--ss-inspector-width"), "240px");
    s.win.localStorage = { getItem() { throw new Error("x"); }, setItem() { throw new Error("x"); } };
    s.E.restoreInspectorWidth();
    assert.equal(s.E.applyInspectorWidth(300), 300);
});

test("tooltips: bubble placement, hide delay and native title upgrade", async () => {
    const s = await blank({}, { innerWidth: 1000, innerHeight: 600 });
    const a = s.doc.createElement("button");
    a._rect = { left: 500, top: 100, width: 50, height: 20 };
    s.doc.body.appendChild(a);
    s.E.bindTip(a, "Hello");
    s.E.bindTip(null, "x");
    s.E.bindTip(a, "");
    fire(s.win, a, "mouseenter", { bubbles: false });
    const bubble = s.$(".ss-tip-bubble");
    bubble._rect = { width: 100, height: 30 };
    s.E.showTip(a, "Hello");
    assert.equal(bubble.hidden, false);
    assert.equal(bubble.textContent, "Hello");
    assert.deepEqual([bubble.style.left, bubble.style.top], ["392px", "95px"], "left of the anchor, centred");
    a._rect = { left: 4, top: 100, width: 50, height: 20 };
    s.E.showTip(a, "x");
    assert.equal(bubble.style.left, "62px", "flips to the right");
    a._rect = { left: 4, top: 2, width: 990, height: 20 };
    s.E.showTip(a, "x");
    assert.deepEqual([bubble.style.left, bubble.style.top], ["8px", "8px"], "above, clamped");
    a._rect = { left: 4, top: 590, width: 990, height: 20 };
    s.E.showTip(a, "x");
    assert.equal(bubble.style.top, "552px");
    bubble._rect = { width: 2000, height: 30 };
    a._rect = { left: 900, top: 100, width: 50, height: 20 };
    s.E.showTip(a, "x");
    assert.equal(bubble.style.left, "8px");
    s.E.showTip(null, "x");
    fire(s.win, a, "mouseleave", { bubbles: false });
    s.clock.tick(60);
    assert.equal(bubble.hidden, true);
    fire(s.win, a, "focusin");
    fire(s.win, a, "focusout");
    bubble.remove();
    s.E.showTip(a, "again");
    assert.ok(s.$(".ss-tip-bubble"), "bubble recreated after removal");
    const host = s.doc.createElement("div");
    host.innerHTML = '<b title="Tip one"></b><i title=""></i><u title="x" data-ss-tip="kept"></u>';
    s.E.upgradeNativeTitles(host);
    assert.ok((host.querySelector("b").getAttribute("title")) === null);
    assert.equal(host.querySelector("b").getAttribute("data-ss-tip"), "Tip one");
    assert.equal(host.querySelector("u").getAttribute("title"), "x");
    s.E.upgradeNativeTitles(null);
});

test("tooltips: ``code`` marks dropped, keyboard focus only, hidden on Esc, scroll, dialog close and re-render", async () => {
    const s = await blank({}, { innerWidth: 1000, innerHeight: 600 });
    const a = s.doc.createElement("button");
    a._rect = { left: 500, top: 100, width: 50, height: 20 };
    s.doc.body.appendChild(a);
    s.E.bindTip(a, "Use ``{{ amount }}`` here");
    fire(s.win, a, "mouseenter", { bubbles: false });
    const bubble = s.$(".ss-tip-bubble");
    assert.equal(bubble.textContent, "Use {{ amount }} here", "XC9");
    // XC8: a click or a focus handed back by a dialog shows nothing; keyboard focus does
    s.E.hideTipNow();
    fire(s.win, a, "focusin");
    assert.equal(bubble.hidden, true);
    const realMatches = a.matches;
    a.matches = (sel) => sel === ":focus-visible" || realMatches.call(a, sel);
    fire(s.win, a, "focusin");
    // A17: a keyboard-focus tip waits until focus rests, then sits below the control (not over its neighbours)
    assert.equal(bubble.hidden, true, "tabbing past shows no tip");
    s.clock.tick(600);
    assert.equal(bubble.hidden, false);
    bubble._rect = { width: 100, height: 30 };
    fire(s.win, a, "focusin");
    s.clock.tick(600);
    assert.deepEqual([bubble.style.left, bubble.style.top], ["500px", "128px"], "below the focused control, left-aligned");
    fire(s.win, s.doc.body, "keydown", { key: "Shift" });
    assert.equal(bubble.hidden, false, "a modifier alone keeps it");
    fire(s.win, s.doc.body, "keydown", { key: "a" });
    assert.equal(bubble.hidden, true, "typing hides a focus tip");
    fire(s.win, a, "focusin");
    fire(s.win, a, "focusout");
    s.clock.tick(600);
    assert.equal(bubble.hidden, true, "focus moved on before the delay: no tip");
    fire(s.win, a, "focusin");
    s.clock.tick(600);
    a.matches = realMatches;
    fire(s.win, s.doc.body, "keydown", { key: "Escape" });
    assert.equal(bubble.hidden, true, "Esc");
    fire(s.win, a, "mouseenter", { bubbles: false });
    fire(s.win, s.win, "scroll");
    assert.equal(bubble.hidden, false, "the scroll that brings a tabbed-to field into view keeps (and moves) its tip");
    s.clock.tick(400);
    fire(s.win, s.win, "scroll");
    assert.equal(bubble.hidden, true, "scroll");
    fire(s.win, a, "mouseenter", { bubbles: false });
    s.doc.dispatchEvent(new s.win.Event("ss-modal-release"));
    assert.equal(bubble.hidden, true, "a SporeUI dialog closed");
    fire(s.win, a, "mouseenter", { bubbles: false });
    a.remove(); // re-rendered away without a mouseleave
    s.clock.tick(300);
    assert.equal(bubble.hidden, true, "anchor gone");
    // a real dialog release fires that event
    const b = s.doc.createElement("button");
    s.doc.body.appendChild(b);
    s.E.bindTip(b, "Opener");
    b.focus();
    s.E.deleteAsset({ name: "x" });
    fire(s.win, b, "mouseenter", { bubbles: false });
    assert.equal(bubble.hidden, false);
    fire(s.win, s.doc.body, "keydown", { key: "Escape" });
    await settle();
    assert.equal(bubble.hidden, true);
});

test("upgraded titles keep an accessible name; form rows name their controls", async () => {
    const s = await blank();
    // toolbar: the selects and icon-only buttons kept a name when their title moved to the tooltip
    assert.equal(s.$("#ss-template-select").getAttribute("aria-label"), "Open template");
    assert.equal(s.$("#mc-container-select").getAttribute("aria-label"), "Open scene");
    assert.equal(s.$("#ss-template-select").getAttribute("title"), null);
    assert.equal(s.$("#ss-btn-undo").getAttribute("aria-label"), "Undo", "existing names are kept");
    assert.equal(s.$("#ss-btn-create").getAttribute("aria-label"), null, "visible text is the name");
    const host = s.doc.createElement("div");
    host.innerHTML = "<button title='Zoom ``in``'></button><span title='Plain'></span>" +
        "<label>Size <input title='Pixels'></label><input title='Alone'><input id='withfor' title='Has label'>" +
        "<label for='withfor'>Width</label>";
    s.doc.body.appendChild(host);
    s.E.upgradeNativeTitles(host);
    const [btn, span] = [host.querySelector("button"), host.querySelector("span")];
    assert.equal(btn.getAttribute("aria-label"), "Zoom in");
    assert.equal(span.getAttribute("aria-label"), null, "no aria-label on non-controls");
    const inputs = host.querySelectorAll("input");
    assert.equal(inputs[0].getAttribute("aria-label"), null, "wrapped in a label with text");
    assert.equal(inputs[1].getAttribute("aria-label"), "Alone");
    assert.equal(inputs[2].getAttribute("aria-label"), null, "label[for]");
    // formRow / formRowInline: aria-labelledby points at the visible label
    const input = s.doc.createElement("input");
    const row = s.E.formRow("Opacity", input, "tip");
    s.doc.body.appendChild(row);
    const lblId = row.querySelector("label").getAttribute("id");
    assert.ok(lblId);
    assert.equal(input.getAttribute("aria-labelledby"), lblId);
    const wrap = s.doc.createElement("div");
    wrap.innerHTML = "<label class='ss-toggle'><input type='checkbox'><span></span></label>";
    const inline = s.E.formRowInline("Loop", wrap);
    assert.equal(wrap.querySelector("input").getAttribute("aria-labelledby"), inline.lastChild.getAttribute("id"));
    const named = s.doc.createElement("select");
    named.setAttribute("aria-label", "Font");
    s.E.formRow("Font family", named);
    assert.equal(named.getAttribute("aria-labelledby"), null, "an existing name wins");
    const textBtn = s.doc.createElement("button");
    textBtn.textContent = "Choose";
    s.E.formRow("Image", textBtn);
    assert.equal(textBtn.getAttribute("aria-labelledby"), null);
    const colour = s.doc.createElement("div");
    colour.innerHTML = "<button type='button' class='ss-color__swatch'></button><input class='ss-color__text'>";
    s.E.formRow("Fill", colour);
    assert.ok(colour.querySelector("input").getAttribute("aria-labelledby"), "the field, not the swatch, takes the row label");
    assert.equal(colour.querySelector("button").getAttribute("aria-labelledby"), null);
    s.E.formRow("Empty", null);
    s.E.formRow("", s.doc.createElement("input"));
});

test("Mac: Undo / Redo / Save tooltips show ⌘ keys; other platforms keep Ctrl", async () => {
    const s = await blank(); // the test navigator is MacIntel
    assert.equal(s.$("#ss-btn-undo").getAttribute("data-ss-tip"), "Undo (⌘Z)");
    assert.equal(s.$("#ss-btn-redo").getAttribute("data-ss-tip"), "Redo (⇧⌘Z)");
    assert.equal(s.$("#ss-btn-save").getAttribute("data-ss-tip"), "Save (⌘S)");
    assert.equal(s.$("#mc-btn-redo").getAttribute("data-ss-tip"), "Redo (⇧⌘Z)");
    assert.equal(s.E.macShortcutText("Plain"), "Plain");
    const pc = await blank({}, { extra: { navigator: { platform: "Win32", userAgent: "x", language: "en-US", languages: ["en-US"] } } });
    assert.equal(pc.win.navigator.platform, "Win32");
    assert.equal(pc.$("#ss-btn-undo").getAttribute("data-ss-tip"), "Undo (Ctrl+Z)");
    assert.equal(pc.$("#ss-btn-redo").getAttribute("data-ss-tip"), "Redo (Ctrl+Shift+Z)");
    assert.equal(pc.$(".ss-kbd").textContent, "Ctrl S");
});

test("form building blocks", async () => {
    const s = await blank();
    const E = s.E;
    let built = null;
    const sec = E.buildCollapsibleSection("Timer", "tip", (body) => { built = body; body.textContent = "inside"; }, "3 rules");
    assert.equal(sec.tagName, "DETAILS");
    assert.equal(sec.querySelector(".ss-collapse__title").textContent, "Timer");
    assert.equal(sec.querySelector(".ss-collapse__sum").textContent, "3 rules");
    assert.equal(sec.querySelector("summary").dataset.section, "Timer");
    assert.equal(built.textContent, "inside");
    const unknown = E.buildCollapsibleSection("Something", "", () => {});
    assert.ok(unknown.querySelector(".ss-collapse__icon .ss-ic"));
    const row = E.formRow("Label", s.doc.createElement("input"), "tip");
    assert.equal(row.querySelector("label").textContent, "Label");
    assert.equal(row.getAttribute("data-ss-tip"), "tip");
    assert.equal(E.formRow("Only").children.length, 1);
    const inline = E.formRowInline("Inline", null);
    assert.equal(inline.className, "ss-form-row ss-form-row--inline");
    const seen = [];
    const t = E.buildToggle(true, (v) => seen.push(v));
    assert.equal(t.input.checked, true);
    t.input.checked = false;
    fire(s.win, t.input, "change");
    assert.deepEqual(seen, [false]);
    assert.equal(E.buildToggle(false).input.checked, false);
    const cb = E.formRowCheckbox("Check", true, (v) => seen.push(v), "tip");
    assert.ok(cb.querySelector(".ss-toggle__input").checked);
});

/* ------------------------------------------------------------------ history */

test("undo/redo walk the history; pending debounced edits undo first", async () => {
    const s = await blank();
    const E = s.E;
    const a = await s.add("text");
    const b = await s.add("shape");
    assert.equal(E.state.model.elements.length, 2);
    E.undo();
    assert.deepEqual(plain(E.state.model.elements.map((e) => e.id)), [a.id]);
    E.undo();
    assert.equal(E.state.model.elements.length, 0);
    E.undo();
    assert.equal(E.state.model.elements.length, 0, "bottoms out at the loaded baseline");
    E.redo();
    E.redo();
    assert.deepEqual(plain(E.state.model.elements.map((e) => e.id)), [a.id, b.id]);
    E.redo();
    // a debounced edit not yet in history is undone back to the last snapshot
    E.state.model.elements[0].props.text = "typed";
    E.pushHistoryDebounced();
    E.undo();
    assert.equal(E.state.model.elements[0].props.text, "Hello");
    assert.equal(E.state.future.length, 1);
    E.pushHistory();
    E.pushHistory();
    for (let i = 0; i < 60; i++) { E.state.model.duration_seconds = i; E.pushHistory(); }
    assert.equal(E.state.history.length, 50);
    E.state.model = null;
    E.undo();
    E.redo();
    E.pushHistory();
});

test("IB8: undo/redo bring back the selection, or clear it when that element is gone", async () => {
    const s = await blank();
    const E = s.E;
    const a = await s.add("text");
    await s.add("shape");
    s.select(a.id);
    E.undo(); // back to "text added", which was made with the text selected
    assert.equal(E.state.selectedId, a.id);
    assert.match(s.$("#ss-properties-host .ss-elhead").textContent, new RegExp(a.id));
    E.undo(); // the loaded baseline has no elements
    assert.equal(E.state.selectedId, null);
    assert.match(s.$("#ss-properties-host").textContent, /Select an element/, "inspector shows the empty state, not a blank");
    E.redo();
    assert.equal(E.state.selectedId, a.id);
    // a rename: undo selects the element under its old id, redo under its new one
    E.redo();
    s.select(a.id);
    E.state.model.elements.find((e) => e.id === a.id).id = "renamed";
    E.state.selectedId = "renamed";
    E.pushHistory();
    E.undo();
    assert.equal(E.state.selectedId, a.id);
    E.redo();
    assert.equal(E.state.selectedId, "renamed");
    // undoing an edit selects the element it touched
    s.select(null);
    E.state.model.elements.find((e) => e.id === "renamed").props.text = "edited";
    s.select("renamed");
    E.pushHistory();
    s.select(null);
    E.undo();
    assert.equal(E.state.selectedId, "renamed");
    // a stored selection that no longer exists is cleared
    E.state.history.at(-1).sel = "ghost";
    E.state.history.at(-2).sel = "ghost";
    E.undo();
    assert.equal(E.state.selectedId, null);
});

test("undo/redo back to the saved state clears 'Unsaved changes'", async () => {
    const s = await blank();
    const E = s.E;
    const dirtyText = () => s.$("#ss-dirty-indicator").textContent;
    await s.add("text");
    assert.equal(E.state.dirty, true);
    E.undo();
    assert.equal(E.state.dirty, false, "back to what was loaded");
    assert.equal(dirtyText(), "");
    E.redo();
    assert.equal(E.state.dirty, true);
    E.saveCurrent();
    await settle();
    assert.equal(E.state.dirty, false);
    E.undo();
    assert.equal(E.state.dirty, true, "the loaded state is no longer what is on disk");
    E.redo();
    assert.equal(E.state.dirty, false, "back to what was saved");
    // server-side preview mocks don't count as an edit
    E.state.model.preview_mocks = [{ label: "x" }];
    E.state.model.duration_seconds = 42;
    E.pushHistory();
    E.undo();
    assert.equal(E.state.dirty, false);
});

test("TB11: Undo and Redo are disabled when there is nothing to undo or redo", async () => {
    const s = await blank();
    const E = s.E;
    const undoBtn = s.$("#ss-btn-undo");
    const redoBtn = s.$("#ss-btn-redo");
    assert.deepEqual([undoBtn.disabled, redoBtn.disabled], [true, true]);
    await s.add("text");
    assert.deepEqual([undoBtn.disabled, redoBtn.disabled], [false, true]);
    E.undo();
    assert.deepEqual([undoBtn.disabled, redoBtn.disabled], [true, false]);
    E.redo();
    assert.deepEqual([undoBtn.disabled, redoBtn.disabled], [false, true]);
    E.undo();
    E.state.model.duration_seconds = 9; // a typed edit still waiting for its snapshot
    E.pushHistoryDebounced();
    assert.equal(undoBtn.disabled, false);
    s.clock.tick(250);
    assert.deepEqual([undoBtn.disabled, redoBtn.disabled], [false, true], "a new edit drops the redo stack");
    await E.loadTemplate("zz");
    assert.deepEqual([undoBtn.disabled, redoBtn.disabled], [true, true], "a freshly opened template has no history");
});

test("PV3: undo/redo refresh the preview's mock event buttons", async () => {
    const s = await bootEditor({ template: "giveaway", routes: [["/api/spore-studio/preview/mocks", { preview_mocks: [{ label: "Mock A", event: "x" }] }]] });
    s.E.state.model.duration_seconds = 77;
    s.E.pushHistory();
    s.E.undo();
    s.clock.tick(400);
    await settle();
    assert.match(s.$("#ss-preview-mocks").textContent, /Mock A/);
    s.E.state.model.preview_mocks = [{ label: "Stale", event: "y" }];
    s.E.redo();
    assert.doesNotMatch(s.$("#ss-preview-mocks").textContent, /Stale/);
});

test("TB15: without a template, Save, Undo, Redo, Preview, Upload and Reveal are off", async () => {
    const s = await blank();
    await s.E.loadTemplate("");
    for (const id of ["#ss-btn-save", "#ss-btn-undo", "#ss-btn-redo", "#ss-btn-preview", "#ss-asset-upload", "#ss-asset-reveal"]) {
        assert.equal(s.$(id).disabled, true, id);
    }
    s.$("#ss-btn-preview").click();
    assert.equal(s.E.previewDialogOpen(), false, "no preview stuck on Loading");
    await s.E.loadTemplate("zz");
    for (const id of ["#ss-btn-save", "#ss-btn-preview", "#ss-asset-upload", "#ss-asset-reveal"]) {
        assert.equal(s.$(id).disabled, false, id);
    }
});

test("Save shows 'Saving…' and is disabled while the request is out", async () => {
    let release;
    const s = await blank();
    s.fetch.on("/api/spore-studio/save", () => new Promise((r) => { release = () => r({ ok: true }); }));
    await s.add("text");
    const save = s.$("#ss-btn-save");
    s.E.saveCurrent();
    await settle();
    assert.equal(save.disabled, true);
    assert.match(save.textContent, /Saving…/);
    assert.equal(save.getAttribute("aria-busy"), "true");
    release();
    await settle();
    assert.equal(save.disabled, false);
    assert.match(save.textContent, /^Save/);
    assert.equal(s.E.state.dirty, false);
});

test("TB9/TB10: a failed open is not remembered and keeps the Legacy pill", async () => {
    const s = await blank({}, { models: { zz: blankModel("zz"), yy: blankModel("yy", { legacy: true }) } });
    const sel = s.$("#ss-template-select");
    const opt = s.doc.createElement("option");
    opt.value = "gone";
    opt.textContent = "gone";
    sel.appendChild(opt);
    sel.value = "gone";
    sel.dispatchEvent(new s.win.Event("change"));
    await settle();
    assert.equal(s.E.state.model.template_name, "zz");
    assert.equal(s.win.localStorage.getItem("mycelian-spore-last-template"), "zz", "failed open not stored");
    await s.E.loadTemplate("yy");
    assert.equal(s.$("#ss-load-state").textContent, "Legacy");
    assert.equal(s.win.localStorage.getItem("mycelian-spore-last-template"), "yy");
    await s.E.loadTemplate("gone");
    assert.equal(s.E.state.model.template_name, "yy");
    assert.equal(s.$("#ss-load-state").textContent, "Legacy", "the open legacy template keeps its pill");
    assert.ok(s.$("#ss-load-state").classList.contains("is-warn"));
});

test("?template= in the address follows the open template", async () => {
    const s = await blank({}, { models: { zz: blankModel("zz"), yy: blankModel("yy") } });
    await s.E.loadTemplate("yy");
    const last = s.win.history._stack.filter((e) => e[0] === "replace").at(-1);
    assert.match(last[2], /[?&]template=yy(&|$)/);
    assert.doesNotMatch(last[2], /template=zz/);
});

test("TB13: layout prefs are mirrored to /api/spore-studio/ui-prefs and the server copy wins on start", async () => {
    // desktop app: localStorage is empty at launch, the server remembers
    const groupsKey = "mycelian-spore-blocks-collapsed";
    const s = await bootEditor({
        models: { zz: blankModel("zz"), yy: blankModel("yy") },
        localStorage: { "mycelian-spore-last-template": "" },
        uiPrefs: {
            "mycelian-spore-last-template": "yy",
            "spore-studio-inspector-width": "400",
            "mycelian-spore-canvas-outlines": "0",
        },
    });
    assert.equal(s.E.state.model.template_name, "yy", "last template from the server");
    assert.equal(s.doc.documentElement.style.getPropertyValue("--ss-inspector-width"), "400px");
    assert.ok(!s.$("#ss-stage").classList.contains("ss-show-bounds"));
    assert.equal(s.win.localStorage.getItem("spore-studio-inspector-width"), "400", "cached locally for next time");
    // a change is written locally at once and posted (debounced) to the server
    s.E.applyInspectorWidth(300);
    const group = s.$("#ss-blocks-list .ss-block-group");
    const groupName = group.querySelector(".ss-block-group__title span:nth-child(2)").textContent;
    group.querySelector(".ss-block-group__title").click();
    await s.E.loadTemplate("zz");
    s.clock.tick(600);
    await settle();
    assert.equal(s.uiPrefs["spore-studio-inspector-width"], "300");
    assert.equal(s.uiPrefs["mycelian-spore-last-template"], "zz");
    assert.ok(groupName in JSON.parse(s.uiPrefs[groupsKey]));
    const posts = s.fetch.calls.filter((c) => c.url.includes("/ui-prefs") && c.method === "POST");
    assert.equal(posts.length, 1, "one batched request");

    // browser with local values the server doesn't have yet: they are sent up
    const b = await bootEditor({ template: "zz", models: { zz: blankModel("zz") }, localStorage: { "mycelian-spore-canvas-outlines": "0", "mycelian-spore-last-template": "zz" } });
    b.clock.tick(600);
    await settle();
    assert.equal(b.uiPrefs["mycelian-spore-canvas-outlines"], "0");

    // block groups from the server open/close the palette already on screen
    const c = await bootEditor({ template: "zz", models: { zz: blankModel("zz") }, uiPrefs: { [groupsKey]: JSON.stringify({ [groupName]: true }) } });
    const g = c.$("#ss-blocks-list .ss-block-group");
    assert.ok(g.classList.contains("is-collapsed"));
    assert.equal(g.querySelector(".ss-block-group__title").getAttribute("aria-expanded"), "false");

    // the containers editor shares the helper
    assert.equal(typeof c.win.SporeUiPrefs.set, "function");
    let seen = null;
    c.win.SporeUiPrefs.on("mycelian-container-placeholders", (v) => { seen = v; });
    c.win.SporeUiPrefs.set("mycelian-container-placeholders", "1");
    assert.equal(c.win.SporeUiPrefs.get("mycelian-container-placeholders"), "1");
    assert.equal(seen, null, "handlers run for server values only");

    // an unreachable prefs endpoint changes nothing and sends nothing
    const d = await bootEditor({ template: "zz", models: { zz: blankModel("zz") }, routes: [["/api/spore-studio/ui-prefs", new Error("down")]] });
    assert.equal(d.E.state.model.template_name, "zz");
});

test("TB18/TB12: Reload asks before discarding edits; Reload and Open externally keep the template", async () => {
    const s = await blank();
    s.$("#ss-btn-open-external").click();
    assert.deepEqual(plain(s.win.__opened.at(-1)), ["/spore-studio?external=1&template=zz", "_blank"]);
    await s.add("text");
    const before = s.win.location._assigned.length;
    s.$("#ss-btn-reload").click();
    assert.match(s.doc.body.textContent, /Discard unsaved changes\?/);
    buttonByText(s.doc.body, "Keep editing").click();
    await settle();
    assert.equal(s.win.location._assigned.length, before, "kept editing: no reload");
    s.$("#ss-btn-reload").click();
    buttonByText(s.doc.body, "Discard changes").click();
    await settle();
    assert.match(s.win.location._assigned.at(-1), /^\/spore-studio\?_cb=\d+&template=zz(&external=1)?$/);
    const ev = fire(s.win, s.win, "beforeunload");
    assert.equal(ev.defaultPrevented, false, "already confirmed: no second browser prompt");
    // unsaved container edits count too
    const c = await blank();
    c.win.MycelianContainerEditor = { isDirty: () => true };
    c.$("#ss-btn-reload").click();
    assert.match(c.doc.body.textContent, /Discard unsaved changes\?/);
    // VN7: only the scene has unsaved changes: the scene's own question (it names the scene)
    const d = await blank();
    let asked = 0;
    d.win.MycelianContainerEditor = { isDirty: () => true, confirmDiscard: () => { asked++; return Promise.resolve(true); } };
    const was = d.win.location._assigned.length;
    d.$("#ss-btn-reload").click();
    await settle();
    assert.equal(asked, 1);
    assert.equal(d.win.location._assigned.length, was + 1, "discarded: reloads");
});

test("top bar Reload / Open in browser: in the app they ask the app (with template and scene); in a browser tab Open is hidden", async () => {
    // In the app's frame: a parent window to ask.
    const posted = [];
    const parent = { postMessage: (data, origin) => posted.push([data, origin]) };
    const s = await bootEditor({ template: "zz", models: { zz: blankModel("zz") }, extra: { top: {}, parent },
        routes: [["/api/spore-studio/notify", { ok: true }]] });
    assert.deepEqual(plain(posted[0]), [{ type: "mycelian-spore-host", action: "ready" }, "*"], "says it loaded first thing");
    const right = s.$(".ss-topbar__right");
    const reload = s.$("#ss-btn-reload");
    const open = s.$("#ss-btn-open-external");
    assert.ok(right.contains(reload) && right.contains(open), "both in the top bar");
    const kids = Array.from(right.children);
    assert.ok(kids.indexOf(reload) < kids.indexOf(s.$("#ss-btn-more")), "before ⋯ / Preview / Save");
    assert.equal(open.hidden, false);
    const opened = s.win.__opened.length;
    open.click();
    assert.equal(s.win.__opened.length, opened, "no window.open inside the app");
    assert.deepEqual(plain(posted.at(-1)[0]), { type: "mycelian-spore-host", action: "open-external", template: "zz", scene: "" });
    const assigned = s.win.location._assigned.length;
    reload.click();
    await settle();
    assert.equal(s.win.location._assigned.length, assigned, "the app reloads the frame, not the page itself");
    assert.deepEqual(plain(posted.at(-1)[0]), { type: "mycelian-spore-host", action: "reload", template: "zz", scene: "" });
    // unsaved edits: asks first, and only then asks the app
    await s.add("text");
    const n = posted.length;
    reload.click();
    assert.match(s.doc.body.textContent, /Discard unsaved changes\?/);
    buttonByText(s.doc.body, "Keep editing").click();
    await settle();
    assert.equal(posted.filter((p) => p[0].action === "reload").length, 1, "kept editing: no reload asked");
    assert.ok(posted.length >= n);
    // A browser tab (?external=1): Open in browser is hidden, Reload reloads the page.
    const ext = await bootEditor({ template: "zz", models: { zz: blankModel("zz") }, url: "http://127.0.0.1:5000/spore-studio?template=zz&external=1", extra: { top: {}, parent } });
    assert.equal(ext.$("#ss-btn-open-external").hidden, true);
    assert.equal(ext.$("#ss-btn-reload").hidden, false);
});

test("delete failure: the OBS hint only for files in use, otherwise the server's message", async () => {
    const s = await blank();
    s.fetch.on("/api/spore-studio/delete", { status: 500, body: { error: "[WinError 32] The process cannot access the file because it is being used by another process" } });
    s.E.deleteTemplateNow("zz");
    await settle();
    assert.match(s.toast(), /Close anything that might be using its files/);
    s.clock.tick(60000);
    s.fetch.on("/api/spore-studio/delete", { status: 500, body: { error: "Template sidecar is malformed" } });
    s.E.deleteTemplateNow("zz");
    await settle();
    assert.match(s.toast(), /Template sidecar is malformed/);
    assert.doesNotMatch(s.toast(), /OBS/);
    s.clock.tick(60000);
    s.fetch.on("/api/spore-studio/delete", () => new Error("offline"));
    s.E.deleteTemplateNow("zz");
    await settle();
    assert.match(s.toast(), /Make sure Mycelian is running/);
});

test("preview mocks refresh after edits (and ignore stale or failed replies)", async () => {
    const s = await bootEditor({ template: "giveaway", routes: [["/api/spore-studio/preview/mocks", { preview_mocks: [{ label: "Mock A" }] }]] });
    s.E.modelTouch();
    s.clock.tick(400);
    await settle();
    assert.deepEqual(plain(s.E.state.model.preview_mocks), [{ label: "Mock A" }]);
    const body = JSON.parse(s.fetch.calls.filter((c) => c.url.endsWith("/preview/mocks")).at(-1).body);
    assert.equal(body.model.template_name, "giveaway");
    s.E.schedulePreviewMocksRefresh();
    s.clock.tick(400);
    s.E.state.model.template_name = "other";
    await settle();
    s.fetch.on("/api/spore-studio/preview/mocks", new Error("x"));
    s.E.schedulePreviewMocksRefresh();
    s.clock.tick(400);
    await settle();
    s.fetch.on("/api/spore-studio/preview/mocks", {});
    s.E.schedulePreviewMocksRefresh();
    s.clock.tick(400);
    await settle();
    s.E.state.model.legacy = true;
    s.E.schedulePreviewMocksRefresh();
    s.E.modelTouch();
});

test("preview draft posts while the preview is open and warns once when it fails", async () => {
    const s = await bootEditor({ template: "giveaway" });
    s.E.schedulePreviewDraft();
    s.clock.tick(300);
    assert.equal(s.fetch.calls.filter((c) => c.url.endsWith("/preview/draft")).length, 0, "closed preview: nothing sent");
    s.E.openPreviewDialog();
    await settle();
    s.E.modelTouch();
    s.clock.tick(280);
    await settle();
    const draft = s.fetch.calls.filter((c) => c.url.endsWith("/preview/draft")).at(-1);
    assert.equal(JSON.parse(draft.body).token, s.E.state.previewToken);
    assert.match(s.$("#ss-preview-iframe").getAttribute("src"), /^\/giveaway\?__preview_token=ss-.*&_cb=\d+$/);
    s.fetch.on("/api/spore-studio/preview/draft", { status: 500, body: { error: "x" } });
    await s.E.postPreviewDraft();
    assert.match(s.toast(), /The live preview couldn't update/);
    assert.match(s.toast(), /Click Reload in the preview/);
    s.fetch.on("/api/spore-studio/preview/draft", new Error("down"));
    s.clock.tick(31000);
    await s.E.postPreviewDraft();
    assert.match(s.toast(), /overlay server is running/);
    s.E.state.model.legacy = true;
    await s.E.postPreviewDraft();
});

/* ------------------------------------------------------------------ element tree */

test("uniqueElementId takes the first free number for its own prefix", async () => {
    const s = await blank();
    s.E.state.model.elements = [{ id: "text1" }, { id: "text3" }];
    assert.equal(s.E.uniqueElementId("text"), "text2");
    // counted per prefix: other types' numbers don't push it up (no shape1, shape3, image7)
    assert.equal(s.E.uniqueElementId("shape"), "shape1");
    assert.equal(s.E.uniqueElementId(), "el1");
    s.E.state.model.elements.push({ id: "text2" });
    assert.equal(s.E.uniqueElementId("text"), "text4");
});

test("parent links: invalid parents and cycles are dropped, children follow parents", async () => {
    const s = await blank();
    const model = { elements: [
        { id: "child", type: "text", parent_id: "box" }, { id: "box", type: "container" }, { id: "orphan", type: "text", parent_id: "missing" },
        { id: "nested", type: "text", parent_id: "inner" }, { id: "inner", type: "container", parent_id: "box" },
        { id: "loopA", type: "container", parent_id: "loopB" }, { id: "loopB", type: "container", parent_id: "loopA" },
        { id: "badparent", type: "text", parent_id: "child" }, { id: "untyped", type: "text", parent_id: "plainbox" }, { id: "plainbox" },
    ] };
    s.E.normalizeParentLinksAndReorderElements(model);
    assert.deepEqual(plain(model.elements.map((e) => e.id)), ["box", "child", "inner", "nested", "orphan", "loopA", "loopB", "badparent", "plainbox", "untyped"]);
    assert.equal(model.elements.find((e) => e.id === "orphan").parent_id, undefined);
    assert.equal(model.elements.find((e) => e.id === "loopA").parent_id, undefined);
    assert.equal(model.elements.find((e) => e.id === "badparent").parent_id, undefined);
    assert.equal(model.elements.find((e) => e.id === "untyped").parent_id, "plainbox", "elements without a type count as containers");
    s.E.normalizeParentLinksAndReorderElements({ elements: [] });
    s.E.normalizeParentLinksAndReorderElements({ legacy: true, elements: [{ id: "x", parent_id: "y" }] });
    s.E.normalizeParentLinksAndReorderElements(null);
    assert.equal(s.E.validContainerParent({}, ""), false);
});

test("removing an element removes its subtree and timer controls", async () => {
    const s = await blank();
    const box = await s.add("container");
    const t = await s.add("timer", 5, 5, null, box.id);
    const txt = await s.add("text", 5, 5, null, box.id);
    assert.equal(t.parent_id, box.id);
    assert.ok(s.E.state.model.dynamic_controls.elements.some((c) => c.target_timer_id === t.id));
    assert.deepEqual(Object.keys(plain(s.E.collectSubtreeIds(box.id))).sort(), [t.id, txt.id].sort());
    assert.equal(s.E.descendantSetHas(t.id, s.E.collectSubtreeIds(box.id)), true);
    assert.equal(s.E.descendantSetHas("", {}), false);
    s.E.removeElementAndDescendants(box.id);
    assert.equal(s.E.state.model.elements.length, 0);
    assert.equal(s.E.state.model.dynamic_controls.elements.filter((c) => c.type === "timer_control").length, 0);
    s.E.removeElementAndDescendants(null);
    s.E.state.model.dynamic_controls = null;
    s.E.removeTimerDynamicControls({});
    s.E.state.model.dynamic_controls = { elements: "x" };
    s.E.removeTimerDynamicControls({});
});

test("deleting an element clears what pointed at it; renaming a timer renames its control", async () => {
    const s = await blank();
    const counter = await s.add("counter");
    const logo = await s.add("text");
    const keep = await s.add("text");
    const dc = s.E.state.model.dynamic_controls.elements;
    const cid = counter.counter.counter_id;
    dc.push(
        { type: "counter_control", id: "cc", action: "counter_adjust", target_counter_id: cid },
        { type: "button", id: "adj", action: "counter_adjust", target_counter_id: cid },
        { type: "button", id: "show", action: "element_show", element_id: logo.id },
        { type: "button", id: "other", action: "element_show", element_id: keep.id },
    );
    s.E.removeElementAndDescendants(counter.id);
    const ids = () => s.E.state.model.dynamic_controls.elements.map((c) => c.id);
    assert.deepEqual(plain(ids()), ["adj", "show", "other"], "the counter control for the deleted counter is gone");
    const byId = (id) => s.E.state.model.dynamic_controls.elements.find((c) => c.id === id);
    assert.equal(byId("adj").target_counter_id, undefined, "a button's counter is cleared");
    s.E.removeElementAndDescendants(logo.id);
    assert.equal(byId("show").element_id, "");
    assert.equal(byId("other").element_id, keep.id);
    // a counter id another counter still uses is kept
    const c2 = await s.add("counter");
    const c3 = await s.add("counter");
    c3.counter.counter_id = c2.counter.counter_id;
    s.E.state.model.dynamic_controls.elements.push({ type: "counter_control", id: "shared", target_counter_id: c2.counter.counter_id });
    s.E.removeElementAndDescendants(c2.id);
    assert.ok(byId("shared"));
    s.E.clearRefsToRemovedElements([]);
    // timer rename: id and default label follow, a custom label stays
    const t = await s.add("timer");
    const tc = () => s.E.state.model.dynamic_controls.elements.find((c) => c.type === "timer_control");
    s.E.updateBindingsForRename(t.id, "round");
    assert.deepEqual([tc().target_timer_id, tc().id, tc().label], ["round", s.E.timerControlIdFor("round"), "Timer round"]);
    tc().label = "Round clock";
    s.E.updateBindingsForRename("round", "round2");
    assert.deepEqual([tc().id, tc().label], [s.E.timerControlIdFor("round2"), "Round clock"]);
    s.E.state.model.dynamic_controls.elements.push({ type: "button", id: s.E.timerControlIdFor("round3") });
    s.E.updateBindingsForRename("round2", "round3");
    assert.equal(tc().id, s.E.timerControlIdFor("round2"), "an id another control has is not taken");
});

test("a subathon timer gets a Start/Stop/Reset control card like a timer", async () => {
    const s = await blank();
    const t = await s.add("subathon_timer");
    s.E.ensureTimerDynamicControl(t);
    const controls = s.E.state.model.dynamic_controls.elements.filter((c) => c.type === "timer_control");
    assert.equal(controls.length, 1);
    assert.equal(controls[0].target_timer_id, t.id);
    assert.equal(controls[0].label, "Subathon " + t.id);
    assert.equal(t.data_feed.length, 1);
    assert.equal(t.data_feed[0].actions[0].target, "subathon_add");
});

test("a shoutout card starts with a raid feed on alerts", async () => {
    const s = await blank();
    const c = await s.add("shoutout_card");
    assert.equal(c.data_feed.length, 1);
    assert.equal(c.data_feed[0].actions[0].target, "shoutout_show");
    assert.deepEqual([...c.data_feed[0].source.events], ["next_alert", "instant_alert"]);
    assert.equal(c.props.show_clip, true);
});

test("timer controls are created once per timer", async () => {
    const s = await blank();
    const t = await s.add("timer");
    s.E.ensureTimerDynamicControl(t);
    const controls = s.E.state.model.dynamic_controls.elements.filter((c) => c.type === "timer_control");
    assert.equal(controls.length, 1);
    assert.equal(controls[0].id, s.E.timerControlIdFor(t.id));
    assert.equal(controls[0].label, "Timer " + t.id);
    assert.deepEqual(plain(s.E.listTimersInModel()), [{ id: t.id, label: t.id }]);
    s.E.ensureTimerDynamicControl({ type: "text" });
    s.E.ensureTimerDynamicControl(null);
});

test("a subathon timer's own control lists it as its timer (rpolish 7)", async () => {
    const s = await blank();
    const sub = await s.add("subathon_timer");
    const ctrl = s.E.state.model.dynamic_controls.elements.find((c) => c.type === "timer_control");
    assert.equal(ctrl.target_timer_id, sub.id);
    assert.deepEqual(plain(s.E.listTimersInModel()), [{ id: sub.id, label: sub.id + " (Subathon timer)" }]);
    s.E.renderSourceControlsPanel();
    const sel = control(s.$("#ss-sourcecontrols-host .ss-binding-row"), "Timer");
    assert.equal(sel.value, sub.id, "shown as set, not as broken");
    assert.ok(!/no timers in template/.test(sel.textContent));
});

test("drop targets pick the smallest container under the pointer, never the dragged subtree", async () => {
    const s = await blank();
    const outer = await s.add("container", 0, 0);
    const inner = await s.add("container", 10, 10, null, outer.id);
    const stage = s.$("#ss-stage");
    const node = (id) => s.$('.ss-element[data-spore-id="' + id + '"]');
    node(outer.id)._rect = { left: 0, top: 0, width: 400, height: 300 };
    node(inner.id)._rect = { left: 10, top: 10, width: 100, height: 100 };
    s.doc._elementFromPoint = node(inner.id);
    assert.equal(s.E.pickDropContainerId(stage, 20, 20, null), inner.id);
    assert.equal(s.E.pickDropContainerId(stage, 200, 200, null), outer.id);
    assert.equal(s.E.pickDropContainerId(stage, 20, 20, inner.id), outer.id);
    assert.equal(s.E.pickDropContainerId(stage, 20, 20, outer.id), null);
    node(inner.id)._rect = { left: 0, top: 0, width: 0, height: 0 };
    assert.equal(s.E.pickDropContainerId(stage, 20, 20, null), outer.id);
    assert.equal(s.E.pickDropContainerId(null, 1, 1), null);
    s.doc._elementFromPoint = null;
    assert.equal(s.E.pickDropContainerId(stage, 20, 20), null);
    s.doc._elementFromPoint = node(outer.id);
    s.E.updateCanvasDropHighlight(200, 200, null, false);
    assert.ok(node(outer.id).classList.contains("ss-drop-target"));
    s.E.updateCanvasDropHighlight(200, 200, null, true);
    assert.ok(stage.classList.contains("ss-drop-target-root"));
    assert.ok(!node(outer.id).classList.contains("ss-drop-target"));
    s.E.clearCanvasDropHighlight();
    assert.ok(!stage.classList.contains("ss-drop-target-root"));
    assert.equal(s.E.pointInsideClientRect(5, 5, { left: 0, right: 10, top: 0, bottom: 10 }), true);
    stage.remove();
    s.E.clearCanvasDropHighlight();
    s.E.updateCanvasDropHighlight(1, 1);
});

test("legacy helpers and expose keys", async () => {
    const s = await bootEditor({ template: "follow" });
    const E = s.E;
    assert.equal(E.isLegacyModel(), true);
    assert.equal(E.isLegacyElement({ position: { x: null } }), true);
    assert.equal(E.isLegacyElement(null), true);
    assert.equal(E.isLegacyElement({ position: { x: 1 } }), false);
    assert.equal(E.isReadOnlyLegacyElement({ position: { x: 1 } }), true);
    assert.equal(E.isReadOnlyLegacyElement({ position: { x: null } }), false);
    for (const t of ["text", "image", "video", "progress_bar", "timer", "list", "wheel", "nope"]) {
        assert.ok(Array.isArray(E.exposeKeysForType(t)), t);
    }
    assert.ok(E.exposeKeysForType("video").includes("audio_src"));
    assert.ok(E.exposeKeysForType("timer").includes("auto_start"));
    assert.ok(E.exposeKeysForType("wheel").includes("result_hold_s"));
    assert.ok(E.exposeKeysForType("progress_bar").includes("max_kind"));
    assert.deepEqual(plain(E.exposeKeysForType("nope")), []);
    await s.add("text");
    assert.match(s.toast(), /Legacy templates can't take new blocks/);
});

/* ------------------------------------------------------------------ defaults */

test("progress bar defaults and preview max", async () => {
    const s = await blank();
    const E = s.E;
    const bar = { type: "progress_bar", props: { near_goal_pulse: true } };
    E.ensureProgressBarDefaults(bar);
    assert.deepEqual(plain(bar.progress_source), { counter_id: "", max_kind: "fixed", max: 100, max_counter_id: "" });
    assert.equal(bar.props.near_goal_effect, "pulse", "the legacy flag maps to the pulse effect");
    const bad = { type: "progress_bar", props: { near_goal_effect: "sparkle" } };
    E.ensureProgressBarDefaults(bad);
    assert.equal(bad.props.near_goal_effect, "none");
    E.ensureProgressBarDefaults({ type: "text" });
    E.ensureProgressBarDefaults(null);
    const c = await s.add("counter");
    c.counter.initial_value = 40;
    assert.equal(E.progressMaxForPreview({ type: "progress_bar", progress_source: { max_kind: "counter", max_counter_id: c.counter.counter_id } }), 40);
    assert.equal(E.progressMaxForPreview({ type: "progress_bar", progress_source: { max_kind: "counter", max_counter_id: "none" } }), 100);
    c.counter.progressive = true;
    c.counter.goals = [10, 50, 100];
    assert.equal(E.progressMaxForPreview({ type: "progress_bar", progress_source: { counter_id: c.counter.counter_id } }), 50);
    c.counter.goals = [];
    assert.equal(E.progressMaxForPreview({ type: "progress_bar", progress_source: { counter_id: c.counter.counter_id, max: 77 } }), 77);
    assert.equal(E.progressMaxForPreview({ type: "progress_bar", progress_source: { max: null, max_kind: "fixed" } }), 100);
});

test("a legacy near_goal_pulse progress bar keeps its pulse", async () => {
    const s = await blank();
    const bar = { type: "progress_bar", props: { near_goal_pulse: true } };
    s.E.ensureProgressBarDefaults(bar);
    assert.equal(bar.props.near_goal_effect, "pulse");
    const chosen = { type: "progress_bar", props: { near_goal_pulse: true, near_goal_effect: "shimmer" } };
    s.E.ensureProgressBarDefaults(chosen);
    assert.equal(chosen.props.near_goal_effect, "shimmer", "an explicit effect wins over the legacy flag");
});

test("counters: lookup, initial values, progressive previews and formatting", async () => {
    const s = await blank();
    const E = s.E;
    const c = await s.add("counter");
    assert.equal(E.isCounterElement(c), true);
    assert.equal(E.isCounterElement({ type: "text", counter: {}, text_mode: "counter" }), true);
    assert.equal(E.isCounterElement({ type: "text", counter: {} }), false);
    assert.equal(E.isCounterElement(null), false);
    assert.equal(E.counterElementById(c.counter.counter_id), c);
    assert.equal(E.counterElementById(""), null);
    c.counter.initial_value = 7;
    assert.equal(E.counterInitialValueById(c.counter.counter_id), 7);
    assert.equal(E.counterInitialValueById("missing"), 0);
    delete c.counter.initial_value;
    assert.equal(E.counterInitialValueById(c.counter.counter_id), 0);
    assert.deepEqual(plain(E.normalizeGoalList([10, "x", 5, 20, 20])), [10, 20]);
    assert.deepEqual(plain(E.progressivePreviewState(15, [10, 20], 0)), { value: 15, activeGoal: 20, floor: 10 });
    assert.deepEqual(plain(E.progressivePreviewState(-5, [10, 20], 0)), { value: 0, activeGoal: 10, floor: 0 });
    assert.deepEqual(plain(E.progressivePreviewState("x", [10, 20], "")), { value: 0, activeGoal: 10, floor: null });
    assert.deepEqual(plain(E.progressivePreviewState(99, [10, 20])), { value: 20, activeGoal: 20, floor: 10 });
    assert.equal(E.progressivePreviewState(1, []), null);
    assert.equal(E.formatCounterPreview(null), "");
    assert.equal(E.formatCounterPreview({ initial_value: 3, min: 0, max: 10 }, "{value}/{max} ({min})"), "3/10 (0)");
    assert.equal(E.formatCounterPreview({ progressive: true, goals: [5, 10], initial_value: 7 }, "{value}/{max}"), "7/10");
    assert.equal(E.formatCounterPreview({ progressive: true, goals: [], initial_value: 7 }), "7");
    assert.equal(E.formatCounterPreview({}, "{value}{min}{max}"), "0");
    // The counter's name once, in words ("counter1", not "counter1 (counter1)").
    const words = c.id.charAt(0).toUpperCase() + c.id.slice(1).replace(/_/g, " ");
    assert.deepEqual(plain(E.listCountersInModel()), [{ id: c.counter.counter_id, label: words }]);
    c.id = "bit_counter";
    assert.equal(E.listCountersInModel()[0].label, "Bit counter");
    c.label = "Bits so far";
    assert.equal(E.listCountersInModel()[0].label, "Bits so far", "a block label wins");
    // Two counters that read the same say which counter is which.
    E.state.model.elements.push({ id: "c2", type: "counter", label: "Bits so far", counter: { counter_id: "other" } });
    assert.deepEqual(plain(E.listCountersInModel().map((r) => r.label)), ["Bits so far (" + c.counter.counter_id + ")", "Bits so far (other)"]);
});

test("data sources for pickers filter delta and display-only rows", async () => {
    const s = await blank();
    s.E.state.dataSources = { sources: [{ id: "a" }, { id: "d", delta_only: true }, { id: "c", category: "Delta" }, { id: "x", display_only: true }] };
    assert.deepEqual(s.E.dataSourcesForPicker(false, false, false).map((r) => r.id), ["a", "d", "c", "x"]);
    assert.deepEqual(s.E.dataSourcesForPicker(true).map((r) => r.id), ["d", "c"]);
    assert.deepEqual(s.E.dataSourcesForPicker(false, true).map((r) => r.id), ["a", "c", "x"]);
    assert.deepEqual(s.E.dataSourcesForPicker(false, false, true).map((r) => r.id), ["a", "d", "c"]);
    s.E.state.dataSources = null;
    assert.deepEqual(plain(s.E.dataSourcesForPicker()), []);
});

test("ensure*Defaults fill missing fields without overwriting set ones", async () => {
    const s = await blank();
    const E = s.E;
    const c = { id: "My Counter!", type: "counter" };
    E.ensureCounterDefaults(c);
    assert.deepEqual(plain(c.counter), { counter_id: E.slugifyCounterId("My Counter!"), initial_value: 0, format: "{value}", progressive: false, goals: [], persist: false, database_path: "zz/counters", database_key: E.slugifyCounterId("My Counter!"), rules: [] });
    assert.equal(c.props.scroll, false);
    assert.equal(c.value_animation.type, "fade-in");
    E.ensureCounterDefaults({ type: "text" });
    const d = { type: "data_display" };
    E.ensureDataDisplayDefaults(d);
    assert.deepEqual(plain(d.data_display), { format: "{value}", default_text: "—", refresh_on: [] });
    E.ensureDataDisplayDefaults({ type: "text" });
    const tc = { id: "t", type: "text", text_mode: "counter" };
    E.ensureTextModeDefaults(tc);
    assert.equal(tc.props.text, "{value}");
    assert.equal(tc.counter.database_key, "t");
    const td = { id: "t", type: "marquee", text_mode: "data_display" };
    E.ensureMarqueeDefaults(td);
    assert.deepEqual(plain(td.data_display.source), { kind: "data_source", source: "alert.username" });
    assert.deepEqual(plain(td.data_display.refresh_on), ["instant_alert"]);
    const ts = { type: "text" };
    E.ensureTextModeDefaults(ts);
    assert.equal(ts.text_mode, "static");
    E.ensureTextModeDefaults({ type: "image" });
    E.ensureMarqueeDefaults({ type: "text" });
    const va = { type: "text", value_animation: { enabled: true } };
    E.ensureValueAnimationDefaults(va);
    assert.deepEqual(plain(va.value_animation), { enabled: true, type: "fade-in", duration_ms: 500, easing: "ease-out", pulse: false });
    E.ensureValueAnimationDefaults({ type: "image" });
    const t = { type: "timer", props: { mode: "weird", duration_seconds: "90", limit_seconds: "-5" } };
    E.ensureTimerDefaults(t);
    assert.deepEqual(plain(t.props), { mode: "count_down", duration_seconds: 90, start_seconds: 90, limit_seconds: 0, auto_start: true, format: "{mm}:{ss}",
        until_time: "", until_date: "", stay_hours: 4, at_zero: "stay", zero_text: "", remember: false });
    assert.equal(t.timer, undefined, "the preview state is not stored in the model");
    const legacyTimer = { type: "timer", id: "old_t", timer: { running: false, elapsed: 3 } };
    E.ensureTimerDefaults(legacyTimer);
    assert.equal("timer" in legacyTimer, false, "old saves lose the preview state on the next save");
    const t2 = { type: "timer" };
    E.ensureTimerDefaults(t2);
    assert.equal(t2.props.start_seconds, 300);
    E.ensureTimerDefaults({ type: "text" });
    assert.equal(E.timerFormatPresetValue("{hh}:{mm}:{ss}"), "{hh}:{mm}:{ss}");
    assert.equal(E.timerFormatPresetValue("{s}s"), "custom");
    const clock = { type: "clock" };
    E.ensureClockDefaults(clock);
    assert.deepEqual(plain(clock.props), { format: "HH:mm:ss", timezone: "local", timezone_offset_minutes: 0 });
    E.ensureClockDefaults({ type: "text" });
    const g = { type: "gradient", props: { color_stops: [] } };
    E.ensureGradientDefaults(g);
    assert.equal(g.props.color_stops.length, 2);
    E.ensureGradientDefaults({ type: "text" });
    const sh = { type: "shape" };
    E.ensureShapeDefaults(sh);
    assert.equal(sh.props.shape_kind, "rectangle");
    E.ensureShapeDefaults({ type: "text" });
    const dv = { type: "divider" };
    E.ensureDividerDefaults(dv);
    assert.deepEqual(plain(dv.props), { orientation: "horizontal", thickness: 2 });
    E.ensureDividerDefaults({ type: "text" });
});

test("gradient CSS and shape/divider/gradient node styles", async () => {
    const s = await blank();
    const E = s.E;
    assert.equal(E.buildGradientCss({}), "linear-gradient(90deg, #a855f7 0%, #1e293b 100%)");
    assert.equal(E.buildGradientCss({ gradient_kind: "radial", color_stops: [{ color: "red" }, { stop: 50 }] }), "radial-gradient(circle, red 0%, #000 50%)");
    assert.equal(E.buildGradientCss({ angle: 0, color_stops: [{ color: "#fff", stop: 10 }] }), "linear-gradient(0deg, #fff 10%)");
    assert.equal(E.buildGradientCss(null), "linear-gradient(90deg, #a855f7 0%, #1e293b 100%)");
    const n = () => s.doc.createElement("div");
    const shape = n();
    E.applyShapeDividerGradientStyles(shape, { type: "shape", props: { shape_kind: "ellipse", background_color: "#123456", border_width: 2, border_color: "red", opacity: 0.5 } });
    assert.deepEqual([shape.style.borderRadius, shape.style.borderWidth, shape.style.borderStyle, shape.style.borderColor, shape.style.opacity],
        ["50%", "2px", "solid", "red", "0.5"]);
    const rect = n();
    E.applyShapeDividerGradientStyles(rect, { type: "shape", props: { border_radius: 4 } });
    // No fill set: the overlay draws none, so neither does the canvas.
    assert.deepEqual([rect.style.background, rect.style.borderRadius, rect.style.borderStyle], ["", "4px", ""]);
    const div = n();
    E.applyShapeDividerGradientStyles(div, { type: "divider", props: { orientation: "vertical", thickness: 5, color: "blue", opacity: 0.4 } });
    const line = div.querySelector(".ss-divider-line");
    assert.deepEqual([line.style.width, line.style.height, line.style.background, line.style.opacity], ["5px", "100%", "blue", "0.4"]);
    E.applyShapeDividerGradientStyles(div, { type: "divider", props: {} });
    assert.equal(div.querySelectorAll(".ss-divider-line").length, 1);
    assert.deepEqual([line.style.height, line.style.width], ["2px", "100%"]);
    const grad = n();
    E.applyShapeDividerGradientStyles(grad, { type: "gradient", props: { border_radius: 3, border_width: 1, border_color: "#000", opacity: 1 } });
    assert.match(grad.style.background, /^linear-gradient/);
    assert.deepEqual([grad.style.borderWidth, grad.style.borderStyle, grad.style.borderColor], ["1px", "solid", "#000"]);
    E.applyShapeDividerGradientStyles(n(), { type: "text" });
});

test("clock and timer display formatting", async () => {
    const s = await blank();
    const E = s.E;
    const d = new s.win.Date(2024, 0, 1, 9, 5, 3);
    const clock = (format, timezone, timezone_offset_minutes) => E.formatClockTime({ props: { format, timezone, timezone_offset_minutes } }, d);
    assert.equal(clock("HH:mm:ss", "local"), "09:05:03");
    assert.equal(clock(null, "local"), "09:05:03");
    const off = d.getTimezoneOffset() * 60000;
    const utc = new s.win.Date(d.getTime() + off);
    assert.equal(clock("HH:mm", "utc"), E.pad2(utc.getHours()) + ":" + E.pad2(utc.getMinutes()));
    const plus = new s.win.Date(d.getTime() + off + 120 * 60000);
    assert.equal(clock("HH", "offset", "120"), E.pad2(plus.getHours()));
    assert.equal(clock("HH", "offset", "x"), E.pad2(utc.getHours()));
    const t = { type: "timer", props: { mode: "count_down", start_seconds: 3725, format: "{time}|{hh}|{h}|{mm}|{m}|{ss}|{s}|{total}" } };
    assert.equal(E.formatTimerDisplay(t, 0), "01:02:05|01|1|02|2|05|5|3725");
    t.props.mode = "count_up";
    assert.equal(E.formatTimerDisplay(t, 61.9), "00:01:01|00|0|01|1|01|1|61");
    t.props.mode = "count_down";
    assert.equal(E.formatTimerDisplay(t, 99999).startsWith("00:00:00"), true);
    // Hours the format has no place for count as minutes, minutes as seconds.
    assert.equal(E.formatTimerDisplay({ type: "timer", props: { mode: "count_down", start_seconds: 5400, format: "{mm}:{ss}" } }, 0), "90:00");
    assert.equal(E.formatTimerDisplay({ type: "timer", props: { mode: "count_down", start_seconds: 90, format: "{s}" } }, 0), "90");
    const sub = await s.add("subathon_timer");
    sub.props.initial_s = 5400;
    sub.props.time_format = "{mm}:{ss}";
    E.renderStage();
    assert.match(s.$('.ss-element[data-spore-id="' + sub.id + '"]').textContent, /90:00$/);
});

test("stage previews tick clocks and timers and poll live poll state", async () => {
    const s = await blank({}, { routes: [["/api/spore-studio/poll-state/", { status: "open", options: [{ id: 1, name: "A", votes: 2 }], server_now: 1700000000, ends_at: 1700000060, duration_seconds: 60 }]] });
    const clock = await s.add("clock");
    const up = await s.add("timer");
    up.props.mode = "count_up";
    up.props.limit_seconds = 2;
    Object.assign(s.E.timerPreviewState(up), { running: true, elapsed: 0 });
    const down = await s.add("timer");
    down.props.start_seconds = 1;
    Object.assign(s.E.timerPreviewState(down), { running: true, elapsed: 0 });
    const paused = await s.add("timer");
    Object.assign(s.E.timerPreviewState(paused), { running: false, elapsed: 30 });
    const poll = await s.add("poll");
    poll.props.rotator_enabled = true;
    poll.props.rotator_seconds = 1;
    s.E.renderStage();
    const node = (el) => s.$('.ss-element[data-spore-id="' + el.id + '"]');
    assert.match(node(clock).textContent, /^\d\d:\d\d:\d\d$/);
    assert.equal(node(paused).textContent, "04:30");
    s.clock.tick(1500);
    await settle();
    assert.equal(node(down).textContent, "00:00");
    assert.equal(s.E.timerPreviewState(down).running, false);
    s.clock.tick(1000);
    assert.equal(node(up).textContent, "00:02");
    assert.equal(s.E.timerPreviewState(up).running, false);
    assert.ok(s.fetch.calls.some((c) => c.url.startsWith("/api/spore-studio/poll-state/zz")));
    const before = s.clock.pending();
    s.E.clearStagePreviewIntervals();
    assert.ok(s.clock.pending() < before);
    s.E.state.model = null;
    s.E.startStagePreviewIntervals();
});

/* ------------------------------------------------------------------ palette */

const pane = (s) => s.$("#ss-pane-properties");

test("block palette: groups start open, toggles are remembered, search ranks", async () => {
    const s = await blank();
    const groups = s.$$("#ss-blocks-list .ss-block-group");
    assert.ok(groups.length >= 6);
    assert.ok(groups.every((g) => !g.classList.contains("is-collapsed")), "groups start open");
    assert.equal(s.$("#ss-count-blocks").textContent, String(s.$$("#ss-blocks-list .ss-block").length));
    const title = groups[0].querySelector(".ss-block-group__title");
    assert.equal(title.getAttribute("aria-expanded"), "true");
    title.click();
    assert.equal(title.getAttribute("aria-expanded"), "false");
    const saved = JSON.parse(s.win.localStorage.getItem("mycelian-spore-blocks-collapsed"));
    assert.equal(saved[groups[0].querySelector(".ss-block-group__title span:nth-child(2)").textContent], true);
    s.E.renderBlockPalette();
    assert.ok(s.$$("#ss-blocks-list .ss-block-group")[0].classList.contains("is-collapsed"), "remembered closed");
    const search = s.$("#ss-block-search");
    search.value = "qr";
    fire(s.win, search, "input");
    assert.ok(s.$("#ss-blocks-list").classList.contains("is-searching"));
    const visible = s.$$("#ss-blocks-list .ss-block:not(.is-filtered)").map((b) => b.dataset.blockType);
    assert.deepEqual(visible, ["qr"]);
    assert.ok(s.$$("#ss-blocks-list .ss-block-group.is-empty").length > 0);
    assert.equal(s.E.blockGroupIsCollapsed(null, "x"), false);
    assert.equal(s.E.blockGroupIsCollapsed({ x: true }, "x"), true);
    assert.equal(s.E.blockGroupIsCollapsed({ x: false }, "x"), false);
    s.win.localStorage.setItem("mycelian-spore-blocks-collapsed", "{bad");
    s.E.renderBlockPalette();
    s.win.localStorage = { getItem() { return null; }, setItem() { throw new Error("x"); } };
    s.$$("#ss-blocks-list .ss-block-group__title")[0].click();
    s.$("#ss-blocks-list").remove();
    s.E.renderBlockPalette();
    s.E.filterBlockPalette();
});

/* ------------------------------------------------------------------ colours, fonts, images */

test("colour props allow gradients only on fills; fill CSS keeps url() images on top", async () => {
    const { E } = await blank();
    assert.equal(E.colorPropAllowsGradient({ type: "text" }, "background_color", ""), true);
    assert.equal(E.colorPropAllowsGradient({ type: "qr" }, "background_color", ""), false);
    assert.equal(E.colorPropAllowsGradient({ type: "text" }, "color", "#fff"), false);
    assert.equal(E.colorPropAllowsGradient({ type: "text" }, "color", "linear-gradient(red, blue)"), true);
    assert.equal(E.colorPropAllowsGradient({ type: "progress_bar" }, "fill_color", ""), true);
    assert.equal(E.colorPropAllowsGradient(null, "x", ""), false);
    assert.equal(E.fillBackgroundCss({ background_color: "#fff" }), "#fff");
    assert.equal(E.fillBackgroundCss({ background_color: "linear-gradient(red, blue)", background: "url(a.png) no-repeat, url(b.png)" }), "url(a.png), url(b.png), linear-gradient(red, blue)");
    assert.equal(E.fillBackgroundCss({ background_color: "radial-gradient(red, blue)" }), "radial-gradient(red, blue)");
    assert.equal(E.fillBackgroundCss({}), "");
});

test("buildColorPicker: typed values apply, the popover applies live and Cancel restores", async () => {
    const s = await blank();
    await s.add("shape");
    const got = [];
    const picker = s.E.buildColorPicker("#ff0000", (v) => got.push(v), { title: "Fill", allowGradient: true, presets: ["#000"] });
    s.doc.body.appendChild(picker);
    const text = picker.querySelector(".ss-color__text");
    assert.equal(text.placeholder, "#hex, rgba(...) or a gradient");
    assert.equal(picker.querySelector(".ss-color__swatch").title, "Pick fill");
    text.value = "#00ff00";
    fire(s.win, text, "input");
    fire(s.win, text, "change");
    fire(s.win, text, "change");
    assert.deepEqual(got, ["#00ff00"], "same value is not applied twice");
    picker.querySelector(".ss-color__swatch").click();
    const pop = s.$(".mcp-pop");
    assert.ok(pop, "the shared colour picker opened");
    const t = pop.querySelector("input.is-text");
    t.value = "#0000ff";
    fire(s.win, t, "input");
    assert.equal(got.at(-1), "#0000ff");
    fire(s.win, s.doc.body, "keydown", { key: "Escape" });
    assert.equal(got.at(-1), "#00ff00", "cancel restores the starting colour");
    picker.querySelector(".ss-color__swatch").click();
    s.$(".mcp-pop .mcp-btn.is-primary").click();
    const plainPicker = s.E.buildColorPicker(null, () => {}, { noText: true });
    assert.ok((plainPicker.querySelector(".ss-color__text")) === null);
    assert.equal(plainPicker.querySelector(".ss-color__swatch").title, "Pick a color");
    s.win.MycelianColorPicker = undefined;
    const fallback = s.E.buildColorPicker("#123", () => {});
    s.doc.body.appendChild(fallback);
    fallback.querySelector(".ss-color__swatch").click();
    assert.equal(s.doc.activeElement, fallback.querySelector(".ss-color__text"));
    assert.equal(fallback.querySelector(".ss-color__fill").style.background, "#123");
});

test("fonts: resolve names to files, preview families and @font-face injection", async () => {
    const s = await blank();
    const E = s.E;
    E.state.defaultFonts = [{ filename: "Bebas.ttf", label: "Bebas Neue", css_family: "BebasCSS" }];
    assert.equal(E.resolveFontFilenameFromValue("Bebas Neue"), "Bebas.ttf");
    assert.equal(E.resolveFontFilenameFromValue("BebasCSS"), "Bebas.ttf");
    assert.equal(E.resolveFontFilenameFromValue("bebas neue "), "Bebas.ttf");
    assert.equal(E.resolveFontFilenameFromValue("Other.otf"), "Other.otf");
    assert.equal(E.resolveFontFilenameFromValue("Arial"), "Arial");
    assert.equal(E.resolveFontFilenameFromValue(""), "");
    assert.equal(E.slugifyElementIdForFont("a b/c"), "a_b_c");
    assert.equal(E.slugifyElementIdForFont("__"), "el");
    assert.equal(E.fontExposedInSourceSettings(null), false);
    assert.equal(E.fontExposedInSourceSettings({}), true);
    assert.equal(E.fontExposedInSourceSettings({ source_settings_expose: {} }), true);
    assert.equal(E.fontExposedInSourceSettings({ source_settings_expose: { font_family: false } }), false);
    const el = { id: "title 1", props: { font_family: "Bebas Neue" } };
    E.normalizeElementFontFamily(el);
    assert.equal(el.props.font_family, "Bebas.ttf");
    E.normalizeElementFontFamily({ props: { font_family: "" } });
    E.normalizeElementFontFamily({ props: { font_family: "Unknown" } });
    E.normalizeElementFontFamily(null);
    assert.equal(E.editorFontFamilyForPreview("Bebas Neue", el), '"spore-el-title_1"');
    assert.ok(s.$("#ss-face-spore_el_title_1").textContent.includes("/assets/default_assets/fonts/Bebas.ttf"));
    E.ensureEditorFontFaceLoaded("spore-el-title_1", "Bebas.ttf");
    assert.equal(s.$$("style[id^=ss-face-]").length, 1);
    assert.equal(E.editorFontFamilyForPreview("Bebas.ttf", { id: "x", source_settings_expose: { font_family: false } }), '"ss-editor-font-Bebas_ttf"');
    assert.equal(E.editorFontFamilyForPreview("Arial", null), "Arial");
    // An exposed system font has no file to alias, so it stays by name (as the template writes it).
    assert.equal(E.editorFontFamilyForPreview("Arial", { id: "gp", props: {} }), "Arial");
    assert.equal(E.editorFontFamilyForPreview("", el), "");
    E.ensureEditorFontFaceLoaded("x", "font.css");
});

test("font select: list, custom names and change callbacks", async () => {
    const s = await blank();
    s.E.state.defaultFonts = [{ filename: "A.ttf", label: "Font A" }];
    const got = [];
    const w = s.E.buildFontFamilySelect("Font A", (v) => got.push(v));
    const sel = w.querySelector("select");
    const custom = w.querySelector("input");
    assert.equal(sel.value, "A.ttf");
    assert.equal(custom.style.display, "none");
    setValue(s.win, sel, "__custom__", ["change"]);
    assert.equal(custom.style.display, "block");
    setValue(s.win, custom, "My Font", ["change"]);
    setValue(s.win, sel, "", ["change"]);
    assert.deepEqual(got, ["My Font", ""]);
    // A font that is not a default asset (the "Arial" default, a system font, an earlier custom
    // name) shows as a normal choice rather than "(custom name…)".
    const w2 = s.E.buildFontFamilySelect("Arial", () => {});
    assert.equal(w2.querySelector("select").value, "Arial");
    assert.equal(w2.querySelector("select").options.find((o) => o.value === "Arial").textContent, "Arial");
    assert.equal(w2.querySelector("input").style.display, "none");
    // The font's own name ("Calibri Bold") shows when the server read it; the file stays the value.
    s.E.state.defaultFonts = [{ filename: "calibrib.ttf", label: "calibrib", name: "Calibri Bold" }];
    const named = s.E.buildFontFamilySelect("calibrib", () => {}).querySelector("select");
    assert.equal(named.value, "calibrib.ttf", "an old stem value still finds its file");
    assert.equal(named.options.find((o) => o.value === "calibrib.ttf").textContent, "Calibri Bold");
    // The Style section's summary line uses that name too; other fonts read as their value.
    assert.equal(s.E.appearanceSummary({ props: { font_family: "calibrib.ttf", font_size: 28 } }), "Calibri Bold · 28px");
    assert.equal(s.E.appearanceSummary({ props: { font_family: "Other.otf" } }), "Other");
    assert.equal(s.E.appearanceSummary({ props: { font_family: "Arial" } }), "Arial");
    s.E.state.defaultFonts = [];
    assert.equal(s.E.buildFontFamilySelect("", () => {}).querySelector("option").textContent, "(no fonts in default assets)");
});

test("image source picker lists template images and takes another file or link", async () => {
    const s = await blank();
    assert.deepEqual(plain(s.E.templateImageAssets()), []);
    s.E.state.assetSnapshot = { files: [{ kind: "image", url: "/assets/zz/a.png", rel_path: "a.png" }, { kind: "audio", url: "/x.mp3" }, { kind: "image", url: "/b.png", name: "b.png" }] };
    assert.equal(s.E.templateImageAssets().length, 2);
    const got = [];
    const w = s.E.buildImageSrcPicker("/assets/zz/a.png", (v) => got.push(v));
    const sel = w.querySelector("select");
    assert.equal(sel.value, "/assets/zz/a.png");
    assert.deepEqual(sel.options.map((o) => o.textContent), ["Choose a picture", "a.png", "b.png", "Another file or link…"]);
    setValue(s.win, sel, "/b.png", ["change"]);
    setValue(s.win, sel, "__custom__", ["change"]);
    const input = w.querySelector("input[type=text]");
    assert.equal(input.hidden, false);
    // Typing commits once, on change (D1): no update (or undo step) per keystroke.
    setValue(s.win, input, "https://x/y", ["input"]);
    setValue(s.win, input, "https://x/y.png", ["input"]);
    assert.deepEqual(got, ["/b.png"], "typing alone changes nothing yet");
    setValue(s.win, input, "https://x/y.png", ["change"]);
    assert.deepEqual(got, ["/b.png", "https://x/y.png"]);
    const custom = s.E.buildImageSrcPicker("https://elsewhere", () => {});
    assert.equal(custom.querySelector("select").value, "__custom__");
    s.E.state.assetSnapshot = null;
    assert.equal(s.E.buildImageSrcPicker(null, () => {}).querySelector("option").textContent, "No pictures yet");
});

test("image defaults and counter-range image source section", async () => {
    const s = await blank();
    const c = await s.add("counter");
    const img = await s.add("image", 1, 1, { src: "/x.png" });
    assert.equal(img.src_mode, "static");
    assert.deepEqual(plain(img.counter_src), { counter_id: "", ranges: [], default_src: "/x.png" });
    s.select(img.id);
    setValue(s.win, control(pane(s), "Show"), "from_counter", ["change"]);
    assert.equal(img.src_mode, "from_counter");
    assert.deepEqual(plain(img.counter_image_transition), { enabled: false, type: "fade", duration_ms: 400, easing: "ease-out" });
    setValue(s.win, control(pane(s), "Counter"), c.counter.counter_id, ["change"]);
    assert.equal(img.counter_src.counter_id, c.counter.counter_id);
    buttonByText(pane(s), "+ Add range").click();
    buttonByText(pane(s), "+ Add range").click();
    assert.equal(img.counter_src.ranges.length, 2);
    setValue(s.win, control(pane(s), "Min", 0), "5", ["change"]);
    setValue(s.win, control(pane(s), "Max", 0), "9", ["change"]);
    assert.deepEqual(plain(img.counter_src.ranges[0]), { min: 5, max: 9, src: "" });
    const trans = sectionByTitle(pane(s), "Range change transition");
    assert.ok(trans, "transition section appears with 2+ ranges");
    const toggle = trans.querySelector(".ss-toggle__input");
    setValue(s.win, toggle, true, ["change"]);
    setValue(s.win, control(trans, "Transition type"), "crossfade", ["change"]);
    setValue(s.win, control(trans, "Duration (ms)"), "-5", ["change"]);
    setValue(s.win, control(trans, "Easing"), "linear", ["change"]);
    assert.deepEqual(plain(img.counter_image_transition), { enabled: true, type: "crossfade", duration_ms: 0, easing: "linear" });
    buttonByText(pane(s), "Remove range").click();
    assert.equal(img.counter_src.ranges.length, 1);
    assert.ok((sectionByTitle(pane(s), "Range change transition")) === null);
    const old = { type: "image", src_mode: "from_counter", counter_src: { ranges: "x" }, counter_image_transition: { enabled: true } };
    s.E.ensureImageSrcDefaults(old);
    assert.deepEqual(plain(old.counter_src.ranges), []);
    assert.equal(old.counter_image_transition.type, "fade");
    s.E.ensureImageSrcDefaults({ type: "text" });
    s.E.ensureCounterImageTransitionDefaults({ type: "text" });
});

/* ------------------------------------------------------------------ gradient, timer, progress, counters */

test("gradient stops: add, edit position (clamped) and remove", async () => {
    const s = await blank();
    const g = await s.add("gradient");
    const sec = () => {
        const sum = pane(s).querySelectorAll("summary.ss-collapse__summary").find((x) => x.dataset.section === "Content");
        return sum ? sum.parentNode.querySelector(".ss-collapse__body") : null;
    };
    const stopSummary = () => pane(s).querySelectorAll("summary.ss-collapse__summary").find((x) => x.dataset.section === "Content").querySelector(".ss-collapse__sum").textContent;
    assert.equal(stopSummary(), "2 stops", "the stops sit in the Content card, counted on its header");
    buttonByText(sec(), "+ Add stop").click();
    assert.equal(g.props.color_stops.length, 3);
    assert.equal(stopSummary(), "3 stops");
    const pos = sec().querySelectorAll('input[type="number"]');
    setValue(s.win, pos[2], "150", ["change"]);
    assert.equal(g.props.color_stops[2].stop, 100);
    setValue(s.win, pos[1], "x", ["change"]);
    assert.equal(g.props.color_stops[1].stop, 0);
    sec().querySelectorAll("button").find((b) => b.textContent === "×").click();
    assert.equal(g.props.color_stops.length, 2);
    assert.match(s.$('.ss-element[data-spore-id="' + g.id + '"]').style.background, /gradient/);
});

test("timer section: mode, start/limit, format presets and custom format, preview buttons", async () => {
    const s = await blank();
    const t = await s.add("timer");
    setValue(s.win, prop(pane(s), "Start (seconds)").control, "-9", ["change"]);
    assert.equal(t.props.start_seconds, 0);
    setValue(s.win, prop(pane(s), "Start (seconds)").control, "90", ["change"]);
    assert.deepEqual([t.props.start_seconds, t.props.duration_seconds], [90, 90]);
    setValue(s.win, prop(pane(s), "Mode").control, "count_up", ["change"]);
    assert.equal(t.props.mode, "count_up");
    setValue(s.win, prop(pane(s), "Limit (seconds)").control, "30", ["change"]);
    assert.equal(t.props.limit_seconds, 30);
    setValue(s.win, field(pane(s), "Format"), "{hh}:{mm}:{ss}", ["change"]);
    assert.equal(t.props.format, "{hh}:{mm}:{ss}");
    const histBefore = s.E.state.history.length;
    setValue(s.win, field(pane(s), "Format"), "custom", ["change"]);
    assert.equal(field(pane(s), "Format").value, "custom", "custom stays open even when it matches a preset");
    assert.equal(s.E.state.history.length, histBefore, "picking Custom changes nothing, so it adds no undo step");
    setValue(s.win, prop(pane(s), "Custom format").control, "", ["change"]);
    assert.equal(t.props.format, "{mm}:{ss}");
    setValue(s.win, prop(pane(s), "Custom format").control, "{total}s", ["change"]);
    assert.equal(t.props.format, "{total}s");
    setValue(s.win, field(pane(s), "Format"), "{mm}:{ss}", ["change"]);
    const auto = prop(pane(s), "Auto start").control;
    setValue(s.win, auto, false, ["change"]);
    assert.equal(t.props.auto_start, false);
    // the preview buttons play the canvas copy only: no model change, no undo step, not dirty
    s.clock.tick(300);
    s.E.setDirty(false);
    const histPreview = s.E.state.history.length;
    const before = JSON.stringify(t);
    const preview = sectionByTitle(pane(s), "Preview");
    buttonByText(preview, "Start").click();
    assert.equal(s.E.timerPreviewState(t).running, true);
    buttonByText(sectionByTitle(pane(s), "Preview"), "Pause").click();
    assert.equal(s.E.timerPreviewState(t).running, false);
    s.E.timerPreviewState(t).elapsed = 12;
    buttonByText(sectionByTitle(pane(s), "Preview"), "Reset").click();
    assert.deepEqual(plain(s.E.timerPreviewState(t)), { running: false, elapsed: 0 });
    assert.equal(JSON.stringify(t), before, "the element is untouched");
    assert.equal(s.E.state.history.length, histPreview);
    assert.equal(s.E.state.dirty, false);
});

test("timer custom format: an undo since picking Custom shows the model's preset again", async () => {
    const s = await blank();
    const t = await s.add("timer");
    setValue(s.win, field(pane(s), "Format"), "{hh}:{mm}:{ss}", ["change"]);
    setValue(s.win, field(pane(s), "Format"), "custom", ["change"]);
    assert.equal(field(pane(s), "Format").value, "custom");
    s.E.undo();
    assert.equal(t.props === undefined ? null : s.E.elementByIdFromModel(t.id).props.format, "{mm}:{ss}");
    s.E.renderProperties();
    assert.equal(field(pane(s), "Format").value, "{mm}:{ss}", "the select follows the model after undo");
});

test("progress bar section: value counter, goal counter, fixed max and progressive note", async () => {
    const s = await blank();
    const c = await s.add("counter");
    const goal = await s.add("counter");
    const bar = await s.add("progress_bar");
    setValue(s.win, control(pane(s), "Counter that fills the bar"), c.counter.counter_id, ["change"]);
    assert.equal(bar.progress_source.counter_id, c.counter.counter_id);
    setValue(s.win, prop(pane(s), "Max value").control, "250", ["change"]);
    assert.equal(bar.progress_source.max, 250);
    setValue(s.win, prop(pane(s), "Where 100% comes from").control, "counter", ["change"]);
    setValue(s.win, control(pane(s), "Full at this counter"), goal.counter.counter_id, ["change"]);
    assert.deepEqual([bar.progress_source.max_kind, bar.progress_source.max_counter_id], ["counter", goal.counter.counter_id]);
    setValue(s.win, prop(pane(s), "Where 100% comes from").control, "fixed", ["change"]);
    c.counter.progressive = true;
    c.counter.goals = [10, 20];
    s.select(bar.id);
    assert.match(pane(s).textContent, /This counter uses progressive goals/);
    const empty = await blank();
    await empty.add("progress_bar");
    assert.equal(control(pane(empty), "Counter that fills the bar").options[0].textContent, "(no counters in template)");
});

test("counter section: id rename rewrites references, bounds, progressive goals, persistence", async () => {
    const s = await blank();
    const c = await s.add("counter");
    const bar = await s.add("progress_bar");
    bar.progress_source.counter_id = c.counter.counter_id;
    s.select(c.id);
    setValue(s.win, control(pane(s), "Counter name (used in code)"), "Deaths Total!", ["change"]);
    assert.equal(c.counter.counter_id, "Deaths_Total");
    assert.equal(c.counter.database_key, "Deaths_Total");
    assert.equal(bar.progress_source.counter_id, "Deaths_Total", "references follow the rename");
    assert.equal(control(pane(s), "Counter name (used in code)").value, "Deaths_Total", "the field shows the cleaned id");
    // a custom database key is kept; a duplicate id warns
    c.counter.database_key = "my_db_key";
    const other = await s.add("counter");
    s.select(c.id);
    setValue(s.win, control(pane(s), "Counter name (used in code)"), other.counter.counter_id, ["change"]);
    assert.equal(c.counter.database_key, "my_db_key", "a custom DB key survives a rename");
    assert.match(s.toast(), /already uses/);
    setValue(s.win, control(pane(s), "Counter name (used in code)"), "Deaths_Total", ["change"]);
    c.counter.database_key = "Deaths_Total";
    // other panels list the new id at once (the progress bar's counter menu)
    setValue(s.win, control(pane(s), "Counter name (used in code)"), "kills", ["change"]);
    assert.equal(c.counter.database_key, "kills", "a DB key that followed the id keeps following it");
    s.select(bar.id);
    const counterMenu = pane(s).querySelectorAll("select").find((sel) => sel.options.some((o) => o.value === "kills"));
    assert.ok(counterMenu, "the progress bar lists the renamed counter");
    s.select(c.id);
    setValue(s.win, control(pane(s), "Initial value"), "x", ["change"]);
    assert.equal(c.counter.initial_value, 0);
    setValue(s.win, control(pane(s), "Min"), "", ["change"]);
    assert.equal(c.counter.min, null);
    setValue(s.win, control(pane(s), "Min"), "-3", ["change"]);
    setValue(s.win, control(pane(s), "Max"), "50", ["change"]);
    assert.deepEqual([c.counter.min, c.counter.max], [-3, 50]);
    setValue(s.win, control(pane(s), "Max"), "", ["change"]);
    assert.equal(c.counter.max, null);
    setValue(s.win, prop(pane(s), "Format ({value}, {min}, {max})").control, "{value} deaths", ["change"]);
    assert.equal(c.props.text, "{value} deaths");
    // progressive goals seed from max (100 when empty) and stay ordered
    const prog = pane(s).querySelectorAll(".ss-form-row--inline").find((r) => r.textContent === "Progressive goals").querySelector("input");
    setValue(s.win, prog, true, ["change"]);
    assert.deepEqual(plain(c.counter.goals), [100]);
    buttonByText(pane(s), "+ Add goal").click();
    buttonByText(pane(s), "+ Add goal").click();
    assert.deepEqual(plain(c.counter.goals), [100, 200, 300]);
    setValue(s.win, control(pane(s), "Goal 2"), "50", ["change"]);
    assert.deepEqual(plain(c.counter.goals), [100, 100, 300], "a goal can't be below the previous one");
    setValue(s.win, control(pane(s), "Goal 1"), "400", ["change"]);
    assert.deepEqual(plain(c.counter.goals), [400, 400, 400], "later goals are pushed up");
    setValue(s.win, control(pane(s), "Goal 1"), "abc", ["change"]);
    assert.equal(c.counter.goals[0], 0);
    pane(s).querySelectorAll("button").filter((b) => b.textContent === "Remove").forEach(() => buttonByText(pane(s), "Remove").click());
    assert.deepEqual(plain(c.counter.goals), []);
    assert.ok(control(pane(s), "Max"), "progressive without goals shows Max again");
    buttonByText(pane(s), "+ Add goal").click();
    assert.deepEqual(plain(c.counter.goals), [100]);
    c.counter.max = "abc";
    c.counter.goals = [];
    c.counter.progressive = false;
    s.select(c.id);
    const prog2 = pane(s).querySelectorAll(".ss-form-row--inline").find((r) => r.textContent === "Progressive goals").querySelector("input");
    setValue(s.win, prog2, true, ["change"]);
    assert.deepEqual(plain(c.counter.goals), [100], "non-numeric max seeds 100");
    const persist = pane(s).querySelectorAll(".ss-form-row--inline").find((r) => r.textContent === "Remember the value").querySelector("input");
    setValue(s.win, persist, true, ["change"]);
    setValue(s.win, control(pane(s), "DB path"), " zz/my ", ["change"]);
    setValue(s.win, control(pane(s), "DB key"), " k ", ["change"]);
    assert.deepEqual([c.counter.persist, c.counter.database_path, c.counter.database_key], [true, "zz/my", "k"]);
    assert.match(pane(s).querySelector('[data-hint="other-computer"]').textContent, /only while the overlay runs on this computer/);
});

test("data display section and value animation section", async () => {
    const s = await blank();
    const d = await s.add("data_display");
    setValue(s.win, prop(pane(s), "Format (use {value})").control, "{value} subs", ["change"]);
    setValue(s.win, control(pane(s), "Default text"), "none yet", ["change"]);
    assert.deepEqual([d.data_display.format, d.data_display.default_text], ["{value} subs", "none yet"]);
    const counterText = await s.add("text");
    counterText.text_mode = "counter";
    s.E.ensureTextModeDefaults(counterText);
    const hostDiv = s.doc.createElement("div");
    s.E.renderValueAnimationSection(hostDiv, counterText);
    const sec = sectionByTitle(hostDiv, "Value change animation");
    setValue(s.win, sec.querySelector(".ss-toggle__input"), true, ["change"]);
    setValue(s.win, control(sec, "Animation type"), "tick_up", ["change"]);
    setValue(s.win, control(sec, "Duration (ms)"), "-1", ["change"]);
    setValue(s.win, control(sec, "Easing"), "linear", ["change"]);
    setValue(s.win, sec.querySelectorAll(".ss-toggle__input")[1], true, ["change"]);
    assert.deepEqual(plain(counterText.value_animation), { enabled: true, type: "tick_up", duration_ms: 0, easing: "linear", pulse: true });
    const text = await s.add("text");
    const h2 = s.doc.createElement("div");
    s.E.renderValueAnimationSection(h2, text);
    s.E.renderValueAnimationSection(h2, { type: "image" });
    assert.equal(h2.children.length, 0, "static text and non-text blocks have no value animation");
});

test("counter blocks show the Value change animation settings", async () => {
    const s = await bootEditor({ template: "bitcounter" });
    const c = s.E.state.model.elements.find((e) => e.type === "counter");
    s.select(c.id);
    assert.ok(sectionByTitle(pane(s), "Value change animation"));
    const d = await s.add("data_display");
    s.select(d.id);
    assert.ok(sectionByTitle(pane(s), "Value change animation"), "data display blocks too");
});

/* ------------------------------------------------------------------ data sources */

test("data source select groups by category and keeps unknown current ids", async () => {
    const s = await blank();
    s.E.state.dataSources = { sources: [{ id: "alert.amount", label: "Amount", category: "Alert" }, { id: "stats.x", category: "Stats" }, { id: "plain" }] };
    const got = [];
    const sel = s.E.buildDataSourceSelect("alert.amount", (v) => got.push(v));
    assert.deepEqual(sel.querySelectorAll("optgroup").map((g) => g.label), ["Alert", "Other", "Stats"]);
    assert.equal(sel.value, "alert.amount");
    setValue(s.win, sel, "plain", ["change"]);
    assert.deepEqual(got, ["plain"]);
    const unknown = s.E.buildDataSourceSelect("legacy.thing", null);
    assert.equal(unknown.value, "legacy.thing");
    setValue(s.win, unknown, "", ["change"]);
});

test("alert type and statistic choices fall back to built-in lists", async () => {
    const s = await blank();
    s.E.state.dataSources = {};
    assert.equal(s.E.alertTypeChoices()[0].id, "any");
    assert.ok(s.E.alertTypeChoices().some((r) => r.id === "raid"));
    assert.ok(s.E.sessionStatChoices().some((r) => r.id === "total_bits"));
    s.E.state.dataSources = { alert_types: [{ id: "x" }], session_stat_keys: [{ id: "y" }] };
    assert.deepEqual(plain(s.E.alertTypeChoices()), [{ id: "any", label: "Any alert type" }, { id: "x" }]);
    assert.deepEqual(plain(s.E.sessionStatChoices()), [{ id: "y" }]);
});

test("source spec helpers: detail kinds, hydration and clearing", async () => {
    const { E } = await blank();
    const kinds = ["counter", "counter.{id}", "counter.x", "config.y", "runtime", "runtime.p.k", "twitch.b.p", "stats", "stats.k", "alert.amount", "sub.resub", "chat.x", ""].map(E.sourceDetailKind);
    assert.deepEqual(kinds, ["counter", "counter", "counter", "config", "runtime", "runtime", "twitch", "stats", "stats", "alert", "sub", "", ""]);
    const H = (spec) => { E.hydrateSourceSpec(spec); return plain(spec); };
    assert.deepEqual(H({ source: "counter.{id}" }), { source: "counter" });
    assert.deepEqual(H({ source: "counter.deaths" }), { source: "counter", source_id: "deaths" });
    assert.deepEqual(H({ source: "counter.deaths", source_id: "keep" }), { source: "counter", source_id: "keep" });
    assert.deepEqual(H({ source: "config.{id}" }), { source: "config" });
    assert.deepEqual(H({ source: "config.Color" }), { source: "config", source_id: "Color" });
    assert.deepEqual(H({ source: "runtime.{path}.{key}" }), { source: "runtime" });
    assert.deepEqual(H({ source: "runtime.doc.key.sub" }), { source: "runtime", runtime_path: "doc", runtime_key: "key.sub" });
    assert.deepEqual(H({ source: "twitch.{binding_id}.{path}" }), { source: "twitch" });
    assert.deepEqual(H({ source: "twitch.b1.data.0" }), { source: "twitch", twitch_binding: "b1", twitch_path: "data.0" });
    assert.deepEqual(H({ source: "stats.followers" }), { source: "stats", source_id: "followers" });
    assert.deepEqual(H({ source: "alert.amount" }), { source: "alert.amount" });
    E.hydrateSourceSpec(null);
    const spec = { source: "x", source_id: 1, runtime_path: 1, runtime_key: 1, twitch_binding: 1, twitch_path: 1, alert_type_filter: 1, tier_filter: 1 };
    E.clearSourceDetails(spec);
    assert.deepEqual(plain(spec), { source: "x" });
    assert.equal(E.isSubDeltaSource("sub.gift_sub"), true);
    assert.equal(E.isSubDeltaSource("alert.amount"), false);
    assert.equal(E.slugifyCounterId(""), "counter");
});

test("config field ids and Twitch binding ids are listed from the model", async () => {
    const s = await blank();
    const t = await s.add("text");
    const timer = await s.add("timer");
    const bar = await s.add("progress_bar");
    const img = await s.add("image");
    img.src_var = "LogoSrc";
    const counterText = await s.add("text");
    counterText.text_mode = "counter";
    t.source_settings_expose.color = false;
    // Twitch API rules (data feeds with a twitch_api source): the request id uses the rule's id.
    t.data_feed = [{ id: "r1", source: { kind: "twitch_api", twitch_api: { endpoint: "/users" } } }, { id: "r2", source: { kind: "event", events: ["follow"] } }];
    timer.data_feed = [{ id: "feed3", source: { kind: "twitch_api" } }, { source: { kind: "twitch_api" } }];
    const ids = s.E.listConfigFieldIds().map((r) => r.id);
    for (const id of ["DesignWidth", t.id + "Text", t.id + "_font_size", timer.id + "_mode", timer.id + "_auto_start", bar.id + "_max_kind", "LogoSrc", counterText.id + "_format"]) {
        assert.ok(ids.includes(id), id);
    }
    assert.ok(!ids.includes(t.id + "_color"), "unexposed fields are left out");
    assert.equal(new Set(ids).size, ids.length, "no duplicates");
    assert.deepEqual(plain(s.E.listTwitchBindingIds()), [
        { id: "spore_tw_" + t.id + "_r1", label: "/users (" + t.id + ")" },
        { id: "spore_tw_" + timer.id + "_feed3", label: "spore_tw_" + timer.id + "_feed3" },
    ]);
});

test("buildIdSelect, tier filter select and the alert/tier rules", async () => {
    const s = await blank();
    const got = [];
    const sel = s.E.buildIdSelect("b", [{ id: "a", label: "A" }, { id: "b" }], (v) => got.push(v), "(pick)");
    assert.deepEqual(sel.options.map((o) => o.textContent), ["(pick)", "A", "b"]);
    assert.equal(sel.value, "b");
    setValue(s.win, sel, "a", ["change"]);
    assert.equal(s.E.buildIdSelect("zz", [], () => {}).value, "zz");
    assert.equal(s.E.buildIdSelect("", [], () => {}).options[0].textContent, "(select)");
    const tier = s.E.buildTierFilterSelect(null, (v) => got.push(v));
    assert.equal(tier.value, "any");
    setValue(s.win, tier, "3", ["change"]);
    assert.deepEqual(got, ["a", "3"]);
    s.E.state.dataSources = { sources: [{ id: "alert.months", alert_types: ["sub", "resub"] }, { id: "alert.amount", alert_types: ["bit", "donation"] }, { id: "alert.user" }] };
    assert.equal(s.E.findDataSourceRow("alert.amount").id, "alert.amount");
    assert.equal(s.E.findDataSourceRow("x"), null);
    assert.deepEqual(plain(s.E.alertTypesForSource({ source: "alert.months" })), ["sub", "resub"]);
    assert.deepEqual(plain(s.E.alertTypesForSource(null)), []);
    assert.equal(s.E.wantsTierFilter({ source: "sub.new_sub" }), true);
    assert.equal(s.E.wantsTierFilter({ source: "stats.x" }), false);
    assert.equal(s.E.wantsTierFilter({ source: "alert.months" }), true);
    assert.equal(s.E.wantsTierFilter({ source: "alert.amount" }), false);
    assert.equal(s.E.wantsTierFilter({ source: "alert.user" }), false);
    assert.equal(s.E.wantsTierFilter({ source: "alert.user", alert_type_filter: "giftsub" }), true);
    assert.equal(s.E.wantsTierFilter({ source: "alert.user", alert_type_filter: "raid" }), false);
});

test("data source detail fields for each source kind", async () => {
    const s = await blank();
    await s.add("counter");
    s.E.state.dataSources = { sources: [{ id: "alert.months", alert_types: ["sub", "resub"] }, { id: "alert.only", alert_types: ["raid"] }, { id: "alert.any" }] };
    const changes = [];
    const redraws = [];
    const render = (spec) => {
        const host = s.doc.createElement("div");
        s.E.appendDataSourceDetailFields(host, spec, () => changes.push(plain(spec)), () => redraws.push(1));
        return host;
    };
    const counter = { source: "counter" };
    let host = render(counter);
    setValue(s.win, control(host, "Counter"), control(host, "Counter").options[1].value, ["change"]);
    assert.ok(counter.source_id);
    const config = { source: "config" };
    host = render(config);
    setValue(s.win, control(host, "Setting"), "DesignWidth", ["change"]);
    setValue(s.win, control(host, "Or type its name"), " Custom ", ["change"]);
    assert.equal(config.source_id, "Custom");
    const runtime = { source: "runtime" };
    host = render(runtime);
    setValue(s.win, control(host, "Database path"), " doc ", ["change"]);
    setValue(s.win, control(host, "Database key"), " key ", ["change"]);
    assert.deepEqual([runtime.runtime_path, runtime.runtime_key], ["doc", "key"]);
    const tw = { source: "twitch" };
    host = render(tw);
    setValue(s.win, control(host, "Twitch API rule"), "", ["change"]);
    setValue(s.win, control(host, "Response path"), " data.0.login ", ["change"]);
    assert.equal(tw.twitch_path, "data.0.login");
    const stats = { source: "stats" };
    host = render(stats);
    setValue(s.win, control(host, "Which total"), control(host, "Which total").options[1].value, ["change"]);
    assert.ok(stats.source_id);
    const months = { source: "alert.months", alert_type_filter: "raid" };
    host = render(months);
    assert.equal(months.alert_type_filter, "any", "a filter for a type that lacks the field is reset");
    setValue(s.win, control(host, "Alert type"), "sub", ["change"]);
    assert.deepEqual([months.alert_type_filter, months.fallback], ["sub", 0]);
    assert.ok(control(host, "Tier filter"));
    setValue(s.win, control(host, "Tier filter"), "2", ["change"]);
    assert.equal(months.tier_filter, "2");
    setValue(s.win, control(host, "Alert type"), "", ["change"]);
    assert.equal(months.alert_type_filter, "any");
    const only = { source: "alert.only", alert_type_filter: "raid" };
    host = render(only);
    assert.equal(only.alert_type_filter, "any");
    assert.ok((control(host, "Alert type")) === null, "one carrying type: nothing to choose");
    const sub = { source: "sub.new_sub" };
    host = render(sub);
    assert.equal(sub.tier_filter, "any");
    assert.ok(redraws.length >= 4);
    assert.ok(changes.length >= 8);
});

test("delta editor: fixed, random and data source kinds", async () => {
    const s = await blank();
    s.E.state.dataSources = { sources: [{ id: "alert.amount", category: "Alert" }, { id: "sub.gift_sub", category: "Delta", delta_only: true }, { id: "stats.x", category: "Stats" }] };
    const seen = [];
    const w = s.E.buildDeltaEditor(null, (d) => seen.push(plain(d)));
    s.doc.body.appendChild(w);
    setValue(s.win, control(w, "Value"), "abc", ["change"]);
    assert.equal(seen.at(-1).value, 0);
    assert.equal(control(w, "Amount").options.map((o) => o.textContent).join(" | "),
        "A set number | A random whole number | A random number with decimals | A live value");
    setValue(s.win, control(w, "Amount"), "random_float", ["change"]);
    setValue(s.win, control(w, "Min"), "2", ["change"]);
    setValue(s.win, control(w, "Max"), "6", ["change"]);
    setValue(s.win, control(w, "Decimals"), "1", ["change"]);
    assert.deepEqual(seen.at(-1), { kind: "random_float", value: 0, min: 2, max: 6, decimals: 1 });
    setValue(s.win, control(w, "Amount"), "random_int", ["change"]);
    assert.ok((control(w, "Decimals")) === null);
    setValue(s.win, control(w, "Amount"), "data_source", ["change"]);
    setValue(s.win, control(w, "Source"), "sub.gift_sub", ["change"]);
    assert.equal(seen.at(-1).fallback, 0, "sub sources default the fallback to 0");
    assert.match(control(w, "Fallback").closest(".ss-form-row").getAttribute("data-ss-tip"), /does not match/);
    setValue(s.win, control(w, "Source"), "stats.x", ["change"]);
    setValue(s.win, control(w, "Fallback"), "5", ["change"]);
    assert.deepEqual([seen.at(-1).source, seen.at(-1).source_id, seen.at(-1).fallback], ["stats", "x", 5], "stats.x is split into source + id");
    assert.ok(control(w, "Which total"));
    setValue(s.win, control(w, "Which total"), "total_bits", ["change"]);
    assert.equal(seen.at(-1).source_id, "total_bits");
    const preset = s.E.buildDeltaEditor({ kind: "data_source", source: "counter.abc" }, () => {});
    assert.ok(control(preset, "Counter"));
    assert.equal(control(preset, "Fallback").value, "1");
});
