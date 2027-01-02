// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/spore_studio/container_editor.js on the real editor.html markup: API error
// handling, mode switching, loading/saving/creating/duplicating/deleting containers, the canvas
// (slots, frames, handles, gutters, drag/resize, measuring), the inspectors (container and slot
// settings, sizing and shared spaces, simulate), undo/redo, keyboard shortcuts, palette drag/drop and the preview.

import test from "node:test";
import assert from "node:assert/strict";
import { makeFetch, fire, settle, plain, loadScript } from "./helpers/env.mjs";
import { makeStudioWindow, fireDomReady } from "./helpers/studio.mjs";
import { frameDoc, RED } from "./helpers/frame_doc.mjs";

const SCRIPTS = ["canvas_tools.js", "container_layout.js", "container_measure.js", "obs_dialog.js", "container_tools.js", "container_editor.js"];

function slot(id, over = {}) {
    return Object.assign({
        id, template: "t_" + id, x: 0, y: 0, w: 400, h: 300, z: 1, opacity: 100, visible: true, locked_position: false,
        pointer_events: true, padding: { t: 0, r: 0, b: 0, l: 0 }, fit: "native", design_width: null, design_height: null,
        audio: { muted: false, volume: 100 }, link: null,
    }, over);
}
function model(over = {}) {
    return Object.assign({ name: "Main", route: "main", width: 1920, height: 1080, background: "transparent", spacing: 0, snap: 10, enabled: true,
        slots: [slot("a", { template: "alerts" }), slot("b", { template: "chat", x: 500 })] }, over);
}
const TEMPLATES = { spore: ["poll", "giveaway"], builtin: ["alerts"], legacy: ["chat"] };

function setup(opts = {}) {
    const data = { containers: opts.containers || { main: model(), side: model({ name: "Side", route: "side", slots: [] }) } };
    const fetch = makeFetch([
        [/\/api\/spore-studio\/model\/[^/]+$/, (u) => {
            const name = decodeURIComponent(u.split("/").pop());
            return (opts.models && opts.models[name]) || { status: 404, body: { error: "Not found" } };
        }],
        ["/api/spore-studio/container-templates", () => opts.templates || TEMPLATES],
        ["/api/spore-studio/containers/save", (u, init) => {
            if (opts.saveFails) { return opts.saveFails; }
            const body = JSON.parse(init.body);
            const c = Object.assign({}, body.container, opts.saveReturn || {});
            data.containers[c.route] = c;
            return { container: c };
        }],
        ["/api/spore-studio/containers/create", (u, init) => {
            if (opts.createReply) { return opts.createReply; }
            const c = Object.assign(model({ slots: [] }), { name: JSON.parse(init.body).name, route: JSON.parse(init.body).route });
            data.containers[c.route] = c;
            return { container: c };
        }],
        ["/api/spore-studio/containers/duplicate", (u, init) => {
            if (opts.dupReply) { return opts.dupReply; }
            const c = model({ route: JSON.parse(init.body).new_route });
            data.containers[c.route] = c;
            return { container: c };
        }],
        ["/api/spore-studio/containers/delete", () => opts.deleteReply || { ok: true }],
        ["/api/spore-studio/containers/preview", () => opts.previewReply || { url: "/preview/main" }],
        [/\/api\/spore-studio\/containers\/[^/]+$/, (u) => {
            const route = decodeURIComponent(u.split("/").pop());
            if (opts.openFails && opts.openFails[route]) { return opts.openFails[route]; }
            return data.containers[route] ? JSON.parse(JSON.stringify(data.containers[route])) : { status: 404, body: { error: "Not found" } };
        }],
        ["/api/spore-studio/containers", () => opts.listReply || { containers: Object.values(data.containers).map((c) => ({ name: c.name, route: c.route })) }],
    ]);
    const { win, internals } = makeStudioWindow({ scripts: SCRIPTS, fetch, localStorage: opts.localStorage, confirm: opts.confirm, url: opts.url });
    const C = internals.container_editor;
    const notes = [];
    if (!opts.noNotify) { win.sporeNotify = (o) => notes.push(plain(o)); }
    if (opts.beforeInit) { opts.beforeInit(win); }
    fireDomReady(win);
    const doc = win.document;
    doc.getElementById("mc-canvas")._rect = { left: 0, top: 0, width: 960, height: 540 };
    return { win, C, doc, fetch, notes, data, clock: win.__clock, $: (id) => doc.getElementById(id) };
}
async function containersMode(s) {
    s.$("ss-mode-containers").click();
    await settle();
}
const slotEl = (s, id) => s.doc.querySelector('.mc-slot[data-slot="' + id + '"]');
const tagEl = (s, id) => s.doc.querySelector('.mc-tags .mc-slot__tag[data-slot="' + id + '"]');
async function confirmDialog(s, ok) {
    await settle();
    const overlay = s.doc.querySelector(".ss-create-overlay");
    assert.ok(overlay, "confirm dialog shown");
    overlay.querySelectorAll(".ss-modal__foot button")[ok ? 1 : 0].click();
    await settle();
}

/* ------------------------------------------------------------------ helpers */

test("exports isDirty and tracks unsaved changes", async () => {
    const s = setup();
    assert.equal(s.win.MycelianContainerEditor.isDirty(), false);
    await containersMode(s);
    s.C.__eval("state.dirty = true");
    assert.equal(s.win.MycelianContainerEditor.isDirty(), true);
});

test("api() returns JSON bodies and builds errors with user text only for 4xx", async () => {
    const s = setup();
    s.fetch.on("/ok", { a: 1 }).on("/bad", { status: 400, body: { error: "Route taken" } }).on("/boom", { status: 500, body: { error: "Traceback" } }).on("/nojson", { status: 502, text: "<html>" });
    assert.deepEqual(plain(await s.C.api("/ok")), { a: 1 });
    const bad = await s.C.api("/bad").catch((e) => e);
    assert.equal(bad.message, "Route taken");
    assert.equal(bad.userText, "Route taken");
    assert.equal(bad.status, 400);
    assert.equal(bad.details, "/bad | HTTP 400 | Route taken");
    const boom = await s.C.api("/boom").catch((e) => e);
    assert.equal(boom.userText, "");
    const nojson = await s.C.api("/nojson").catch((e) => e);
    assert.equal(nojson.message, "Request failed (502)");
    assert.equal(nojson.details, "/nojson | HTTP 502");
    assert.equal(s.C.errorDetails(bad), "/bad | HTTP 400 | Route taken");
    assert.equal(s.C.errorDetails(new Error("x")), "x");
    assert.equal(s.C.errorDetails("plain"), "plain");
    assert.equal(s.C.errorDetails(null), "");
    assert.equal(s.C.failReason(bad, "saving"), "Route taken");
    assert.equal(s.C.failReason(boom, "saving"), "Something went wrong while saving.");
    assert.equal(s.C.failReason(new Error("net"), "saving"), "Spore Studio couldn't reach Mycelian.");
    assert.match(s.C.failHint(boom), /Try again/);
    assert.match(s.C.failHint(null), /Mycelian is running/);
});

test("notify falls back to the in-page toast without sporeNotify", () => {
    const s = setup({ noNotify: true });
    s.C.notify({ type: "error", title: "T", message: "M", hint: "" });
    const toast = s.$("ss-toast");
    assert.equal(toast.textContent, "T M");
    assert.ok(toast.classList.contains("ss-toast--error"));
    assert.ok(toast.classList.contains("visible"));
    s.clock.tick(10000);
    assert.ok(!toast.classList.contains("visible"));
    s.C.notify({ type: "success", title: "Saved" });
    assert.ok(toast.classList.contains("ss-toast--success"));
    s.clock.tick(3500);
    assert.ok(!toast.classList.contains("visible"));
    toast.remove();
    s.C.localToast("x", "info");
});

test("snapValue, clamp, embedSrc, suggestRoute, blankSlot", async () => {
    const s = setup();
    await containersMode(s);
    assert.equal(s.C.snapValue(23), 20);
    s.C.__eval("state.model.snap = 0");
    assert.equal(s.C.snapValue(23.6), 24);
    assert.equal(s.C.clamp(5, 0, 3), 3);
    // SCENES-1: pages on the canvas only pretend and never make a sound, whatever the box's volume is.
    assert.equal(s.C.embedSrc(slot("x", { template: "boo chat" })), "/boo%20chat?mycelian_embed=1&mycelian_volume=0&mycelian_muted=1&mycelian_pretend=1");
    assert.equal(s.C.embedSrc(slot("x", { audio: { muted: false, volume: 80 } })), "/t_x?mycelian_embed=1&mycelian_volume=0&mycelian_muted=1&mycelian_pretend=1");
    assert.equal(s.C.suggestRoute("  My Stream Layout! "), "my_stream_layout");
    // Only a suggestion for the New scene form; saved addresses named "container" keep working.
    assert.equal(s.C.suggestRoute("API"), "scene");
    assert.equal(s.C.suggestRoute("__"), "scene");
    assert.equal(s.C.suggestRoute(null), "scene");
    assert.equal(s.C.suggestRoute("x".repeat(60)).length, 48);
    const b = plain(s.C.blankSlot("poll", 10.4, 20.6));
    assert.equal(b.template, "poll");
    assert.deepEqual([b.x, b.y, b.w, b.h, b.z], [10, 21, 960, 360, 2]);
    assert.match(b.id, /^slot[a-z0-9]+$/);
});

/* ------------------------------------------------------------------ modes and loading */

test("switching to containers loads the list, templates and the first container", async () => {
    const s = setup();
    await containersMode(s);
    assert.ok(s.$("ss-root").classList.contains("ss-root--containers"));
    assert.equal(s.$("ss-mode-containers").getAttribute("aria-selected"), "true");
    assert.deepEqual(s.$("mc-container-select").options.map((o) => o.textContent), ["Main  /main", "Side  /side"]);
    assert.equal(s.$("mc-container-select").value, "main");
    assert.deepEqual(s.doc.querySelectorAll("#mc-template-list h4").map((h) => h.firstChild.textContent), ["Spore Studio", "Built-in", "Legacy templates"]);
    assert.deepEqual(s.doc.querySelectorAll("#mc-template-list .mc-group__count").map((n) => n.textContent), ["2", "1", "1"]);
    assert.equal(s.doc.querySelectorAll(".mc-slot").length, 2);
    assert.equal(tagEl(s, "a").querySelector(".mc-slot__label").textContent, "alerts");
    assert.equal(s.$("mc-canvas").style.width, "1920px");
    assert.match(s.$("mc-canvas").style.transform, /^scale\(/);
    s.$("ss-mode-containers").click(); // same mode: nothing
    s.$("ss-mode-templates").click();
    assert.ok(!s.$("ss-root").classList.contains("ss-root--containers"));
});

test("an empty container list shows the empty inspector; list failures notify", async () => {
    const s = setup({ containers: {} });
    await containersMode(s);
    const empty = s.doc.querySelector("#mc-inspector-host .ss-empty");
    assert.match(empty.textContent, /^No scene yet\. A scene puts several templates on one OBS browser source\./);
    empty.querySelector(".ss-btn--primary").click();
    await settle();
    assert.ok(s.doc.querySelector(".ss-create-overlay"), "the empty state's New scene button opens the create form");
    const f = setup({ listReply: { status: 500, body: { error: "db" } } });
    await containersMode(f);
    assert.equal(f.notes.at(-1).title, "Couldn't load your scenes");
    assert.equal(f.notes.at(-1).dedupe, "containers_list");
});

test("init does nothing without the container markup", () => {
    const { win, internals } = makeStudioWindow({ scripts: SCRIPTS, body: "<div></div>" });
    fireDomReady(win);
    assert.equal(internals.container_editor.state.mode, "templates");
});

test("choosing another container loads it; a failed open restores the selection", async () => {
    const s = setup({ openFails: { side: { status: 500, body: {} } } });
    await containersMode(s);
    const sel = s.$("mc-container-select");
    sel.value = "side";
    fire(s.win, sel, "change");
    await settle();
    assert.equal(sel.value, "main");
    assert.equal(s.notes.at(-1).title, "Couldn't open scene “/side”");
    assert.equal(s.notes.at(-1).dedupe, "container_open:side");
    const t = setup();
    await containersMode(t);
    t.$("mc-container-select").value = "side";
    fire(t.win, t.$("mc-container-select"), "change");
    await settle();
    assert.equal(t.C.state.model.route, "side");
});

test("a dirty container asks before switching containers or modes", async () => {
    const s = setup();
    await containersMode(s);
    s.C.commit(() => { s.C.state.model.name = "Edited"; });
    assert.equal(s.$("mc-dirty").textContent, "Unsaved changes");
    const sel = s.$("mc-container-select");
    sel.value = "side";
    fire(s.win, sel, "change");
    assert.equal(sel.value, "main", "selection snaps back while asking");
    await confirmDialog(s, false);
    assert.equal(s.C.state.model.route, "main");
    sel.value = "side";
    fire(s.win, sel, "change");
    await confirmDialog(s, true);
    assert.equal(sel.value, "side");
    await settle();
    assert.equal(s.C.state.model.route, "side");
    s.C.commit(() => { s.C.state.model.name = "Edited again"; });
    s.$("ss-mode-templates").click();
    await confirmDialog(s, false);
    assert.equal(s.C.state.mode, "containers");
    s.$("ss-mode-templates").click();
    await confirmDialog(s, true);
    assert.equal(s.C.state.mode, "templates");
    assert.equal(s.C.state.model.name, "Side", "edits discarded");
    assert.equal(s.C.state.dirty, false);
});

/* ------------------------------------------------------------------ canvas */

test("renderCanvas draws slots, frames, missing templates, ghosts and gutters", async () => {
    const m = model({ spacing: 0, slots: [
        slot("a", { template: "alerts", y: 0, h: 300, link: { id: "L", axis: "vertical", role: "locked", when_empty: "collapse", min_px: 0, min_pct: 0, max_px: null, max_pct: null } }),
        slot("b", { template: "chat", y: 400, link: { id: "L", axis: "vertical", role: "flexible", when_empty: "collapse", min_px: 0, min_pct: 0, max_px: null, max_pct: null } }),
        slot("c", { template: "gone", x: 900 }),
        slot("d", { template: "poll", x: 1200, visible: false }),
        slot("e", { template: "giveaway", x: 1400, fit: "scale", design_width: 800, design_height: 600 }),
    ] });
    const s = setup({ containers: { main: m } });
    await containersMode(s);
    const frameA = slotEl(s, "a").querySelector("iframe");
    assert.equal(frameA.getAttribute("src"), "/alerts?mycelian_embed=1&mycelian_volume=0&mycelian_muted=1&mycelian_pretend=1");
    assert.equal(frameA.getAttribute("allow"), "autoplay");
    assert.ok(slotEl(s, "c").classList.contains("is-missing"));
    assert.equal(tagEl(s, "c").querySelector(".mc-slot__label").textContent, "gone (missing)");
    assert.ok((slotEl(s, "c").querySelector("iframe")) === null);
    assert.equal(slotEl(s, "d").querySelector(".mc-placeholder").textContent, "poll");
    assert.equal(slotEl(s, "d").style.outline, "1px dashed var(--ss-text-muted)");
    assert.match(slotEl(s, "e").querySelector("iframe").style.transform, /^scale\(0\.5\)$/);
    assert.equal(s.$("mc-warnings").hidden, false);
    assert.match(s.$("mc-warnings").textContent, /\u201cgone\u201d was not found/);
    assert.equal(s.doc.querySelectorAll(".mc-gutter--v").length, 1);
    // measuring shrinks the fits-content slot and draws its drawn-size ghost
    frameA.contentDocument = frameDoc([{ rect: [0, 0, 400, 300], children: [{ rect: [10, 20, 100, 50], style: RED }] }]);
    frameA._rect = { width: 400, height: 300 };
    fire(s.win, frameA, "load", { bubbles: false });
    s.clock.tick(200);
    assert.deepEqual(plain(s.C.state.used), { a: { w: 100, h: 50 } });
    assert.equal(slotEl(s, "a").style.height, "50px");
    assert.ok(s.doc.querySelector(".mc-designated"));
    assert.equal(slotEl(s, "a").querySelector("iframe"), frameA, "frames are kept, not reloaded");
    assert.equal(frameA.style.top, "-20px");
});

test("measureFrame uses the shared measurer; a template's own size report wins", async () => {
    const link = { id: "L", axis: "vertical", role: "locked", when_empty: "collapse", min_px: 0, min_pct: 0, max_px: null, max_pct: null };
    const s = setup({ containers: { main: model({ slots: [slot("a", { template: "alerts", link }), slot("b", { template: "chat", y: 300, link: Object.assign({}, link, { role: "flexible" }) })] }) } });
    await containersMode(s);
    const frame = (doc) => ({ contentDocument: doc, clientWidth: 400, clientHeight: 300, getAttribute: () => "zz" });
    // Same rules as the live page: transparent wrapper and faded panel ignored.
    const page = frameDoc([{ rect: [0, 0, 400, 300], children: [
        { rect: [30, 40, 10.2, 10], style: RED },
        { rect: [0, 0, 400, 300], style: Object.assign({ opacity: "0" }, RED) },
    ] }]);
    assert.deepEqual(plain(s.C.measureFrame(frame(page))), { w: 11, h: 10, x: 30, y: 40 });
    assert.deepEqual(plain(s.C.measureFrame(frame(frameDoc([])))), { empty: true });
    assert.equal(s.C.measureFrame({ getAttribute: () => "zz", get contentDocument() { throw new Error("cross-origin"); } }), null);
    // A size reported by the template in slot a beats measuring, until it says auto.
    const frameA = slotEl(s, "a").querySelector("iframe");
    frameA.contentWindow = { name: "a" };
    frameA.contentDocument = frameDoc([{ rect: [0, 0, 400, 100], style: RED }]);
    frameA._rect = { width: 400, height: 300 };
    const post = (data) => s.win.dispatchEvent(Object.assign(new s.win.Event("message"), { data, source: frameA.contentWindow }));
    post({ type: "mycelian-content-size", width: 400, height: 40 });
    assert.deepEqual(plain(s.C.measureFrame(frameA)), { w: 400, h: 40, x: 0, y: 0 });
    s.clock.tick(200);
    assert.deepEqual(plain(s.C.state.used), { a: { w: 400, h: 40 } });
    post({ type: "mycelian-content-size", auto: true });
    s.clock.tick(200);
    assert.deepEqual(plain(s.C.state.used), { a: { w: 400, h: 100 } });
    // An empty template closes its box and the filler takes the room.
    frameA.contentDocument = frameDoc([]);
    s.C.runMeasure();
    assert.deepEqual(plain(s.C.state.used), { a: { empty: true } });
    assert.equal(slotEl(s, "a").style.height, "0px");
    assert.equal(slotEl(s, "b").style.height, "600px");
});

test("placeholders mode skips frames, is remembered and stops measuring", async () => {
    const s = setup();
    await containersMode(s);
    s.$("mc-btn-placeholders").click();
    assert.equal(s.win.localStorage.getItem("mycelian-container-placeholders"), "1");
    assert.ok(s.$("mc-btn-placeholders").classList.contains("is-on"));
    assert.ok((slotEl(s, "a").querySelector("iframe")) === null);
    assert.equal(slotEl(s, "a").querySelector(".mc-placeholder").textContent, "alerts");
    s.C.scheduleMeasure();
    s.C.runMeasure();
    s.$("mc-btn-placeholders").click();
    assert.ok(slotEl(s, "a").querySelector("iframe"));
    const remembered = setup({ localStorage: { "mycelian-container-placeholders": "1" } });
    assert.ok(remembered.$("mc-btn-placeholders").classList.contains("is-on"));
});

test("placeholders go through editor.js's prefs helper (server copy for the desktop app)", async () => {
    const sets = [];
    const handlers = {};
    const s = setup({ beforeInit: (win) => {
        win.SporeUiPrefs = { get: () => null, set: (k, v) => sets.push([k, v]), on: (k, fn) => { handlers[k] = fn; } };
    } });
    await containersMode(s);
    s.$("mc-btn-placeholders").click();
    assert.deepEqual(sets, [["mycelian-container-placeholders", "1"]]);
    // the server's value arrives after start-up (desktop window: no localStorage)
    handlers["mycelian-container-placeholders"]("0");
    assert.equal(s.C.state.placeholders, false);
    assert.ok(!s.$("mc-btn-placeholders").classList.contains("is-on"));
    handlers["mycelian-container-placeholders"]("1");
    assert.ok(s.$("mc-btn-placeholders").classList.contains("is-on"));
});

test("discard() throws away unsaved container edits (used by the tour)", async () => {
    const s = setup();
    await containersMode(s);
    s.C.state.model.width = 1000;
    s.C.state.dirty = true;
    s.win.MycelianContainerEditor.discard();
    assert.equal(s.win.MycelianContainerEditor.isDirty(), false);
    assert.equal(s.C.state.model.width, 1920);
});

test("clicking a slot selects it and shows handles; clicking the canvas clears", async () => {
    const s = setup();
    await containersMode(s);
    fire(s.win, slotEl(s, "a"), "mousedown", { button: 2 });
    assert.equal(s.C.state.selectedId, null, "right clicks are ignored");
    fire(s.win, slotEl(s, "a"), "mousedown", { button: 0, clientX: 10, clientY: 10 });
    fire(s.win, s.doc, "mouseup", {});
    assert.equal(s.C.state.selectedId, "a");
    assert.ok(slotEl(s, "a").classList.contains("is-selected"));
    assert.deepEqual(slotEl(s, "a").querySelectorAll(".mc-handle").map((h) => h.dataset.dir), ["e", "s", "se", "w", "n", "ne", "sw", "nw"]);
    assert.equal(s.doc.querySelector("#mc-inspector-host .mc-head .ss-elhead__id").textContent, "alerts");
    fire(s.win, slotEl(s, "a"), "mousedown", { button: 0 }); // mousedown on a child target bubbles to the canvas listener too
    fire(s.win, s.doc, "mouseup", {});
    fire(s.win, s.$("mc-canvas"), "mousedown", {});
    assert.equal(s.C.state.selectedId, null);
});

test("dragging a slot moves it on the snap grid and is undoable", async () => {
    const s = setup();
    await containersMode(s);
    fire(s.win, slotEl(s, "a"), "mousedown", { button: 0, clientX: 0, clientY: 0 });
    fire(s.win, s.doc, "mousemove", { clientX: 52, clientY: 26 }); // canvas is shown at 0.5 scale
    assert.deepEqual([s.C.selectedSlot().x, s.C.selectedSlot().y], [100, 50]);
    assert.equal(s.C.state.dirty, true);
    fire(s.win, s.doc, "mouseup", {});
    fire(s.win, s.doc, "mousemove", { clientX: 500, clientY: 500 });
    assert.equal(s.C.selectedSlot().x, 100, "moves stop after mouseup");
    s.$("mc-btn-undo").click();
    assert.equal(s.C.state.model.slots[0].x, 0);
    assert.equal(s.C.state.dirty, false, "back to the saved copy");
    s.$("mc-btn-redo").click();
    assert.equal(s.C.state.model.slots[0].x, 100);
    s.C.undo();
    s.C.undo();
    s.C.redo();
    s.C.redo();
    assert.equal(s.C.state.model.slots[0].x, 100);
});

test("locked-position slots select without dragging; linked slots still move", async () => {
    const m = model({ slots: [slot("a", { locked_position: true }), slot("b", { x: 500, link: { id: "L", axis: "horizontal", role: "locked" } }), slot("c", { x: 900, y: 600, link: { id: "M", axis: "vertical", role: "locked" } })] });
    const s = setup({ containers: { main: m } });
    await containersMode(s);
    fire(s.win, slotEl(s, "a"), "mousedown", { button: 0, clientX: 0, clientY: 0 });
    fire(s.win, s.doc, "mousemove", { clientX: 50, clientY: 50 });
    assert.equal(s.C.state.model.slots[0].x, 0);
    for (const id of ["b", "c"]) {
        fire(s.win, slotEl(s, id), "mousedown", { button: 0, clientX: 0, clientY: 0 });
        fire(s.win, s.doc, "mousemove", { clientX: 20, clientY: 20 });
        fire(s.win, s.doc, "mouseup", {});
    }
    assert.equal(s.C.state.model.slots[1].y, 40);
    assert.equal(s.C.state.model.slots[2].y, 640);
});

test("resize handles change size from each edge with a 20px minimum", async () => {
    const s = setup();
    await containersMode(s);
    s.C.state.selectedId = "b";
    s.C.renderCanvas();
    const handle = (dir) => slotEl(s, "b").querySelector(".mc-handle--" + dir);
    fire(s.win, handle("se"), "mousedown", { clientX: 0, clientY: 0 });
    fire(s.win, s.doc, "mousemove", { clientX: 50, clientY: 25 });
    fire(s.win, s.doc, "mouseup", {});
    assert.deepEqual(["w", "h"].map((k) => s.C.selectedSlot()[k]), [500, 350]);
    fire(s.win, handle("w"), "mousedown", { clientX: 0, clientY: 0 });
    fire(s.win, s.doc, "mousemove", { clientX: 50, clientY: 0 });
    fire(s.win, s.doc, "mouseup", {});
    assert.deepEqual(["x", "w"].map((k) => s.C.selectedSlot()[k]), [600, 400]);
    fire(s.win, handle("n"), "mousedown", { clientX: 0, clientY: 0 });
    fire(s.win, s.doc, "mousemove", { clientX: 0, clientY: 1000 });
    fire(s.win, s.doc, "mouseup", {});
    assert.deepEqual(["y", "h"].map((k) => s.C.selectedSlot()[k]), [330, 20]);
    s.C.state.selectedId = null;
    s.C.startResize({ preventDefault() {}, clientX: 0, clientY: 0 }, "e");
});

test("every box gets all resize handles and shows its drawn size while dragging; gutters change spacing", async () => {
    const link = (role, axis) => ({ id: "L", axis, role, when_empty: "collapse", min_px: 0, min_pct: 0, max_px: null, max_pct: null });
    const m = model({ slots: [slot("a", { x: 0, link: link("flexible", "horizontal") }), slot("b", { x: 500, link: link("locked", "horizontal") })] });
    const s = setup({ containers: { main: m } });
    await containersMode(s);
    s.C.state.selectedId = "a";
    s.C.renderCanvas();
    assert.deepEqual(slotEl(s, "a").querySelectorAll(".mc-handle").map((h) => h.dataset.dir), ["e", "s", "se", "w", "n", "ne", "sw", "nw"]);
    assert.equal(slotEl(s, "a").style.width, "500px", "fills up to b (space is x=0..900)");
    const handle = slotEl(s, "a").querySelector(".mc-handle--s");
    fire(s.win, handle, "mousedown", { clientX: 0, clientY: 0 });
    fire(s.win, s.doc, "mousemove", { clientX: 0, clientY: 2 });
    assert.equal(s.C.state.dragging, false, "a couple of pixels of jitter is still a click");
    fire(s.win, s.doc, "mousemove", { clientX: 0, clientY: 5 });
    assert.equal(slotEl(s, "a").style.width, "400px", "drawn size while dragging");
    assert.equal(s.doc.querySelectorAll(".mc-space").length, 0, "no indicators while dragging");
    fire(s.win, s.doc, "mouseup", {});
    assert.equal(s.C.state.dragging, false);
    assert.equal(s.doc.querySelectorAll(".mc-space").length, 1);
    const gutter = s.doc.querySelector(".mc-gutter--h");
    assert.ok(gutter);
    fire(s.win, gutter, "mousedown", { clientX: 0, clientY: 0 });
    fire(s.win, s.doc, "mousemove", { clientX: 20, clientY: 0 });
    assert.equal(s.C.state.model.spacing, 40);
    fire(s.win, s.doc, "mousemove", { clientX: 500, clientY: 0 });
    assert.equal(s.C.state.model.spacing, 200, "clamped");
    fire(s.win, s.doc, "mouseup", {});
    const v = setup({ containers: { main: model({ spacing: 12, slots: [slot("a", { y: 0, link: link("flexible", "vertical") }), slot("b", { y: 500, link: link("locked", "vertical") })] }) } });
    await containersMode(v);
    v.C.state.selectedId = "a";
    v.C.renderCanvas();
    assert.deepEqual(slotEl(v, "a").querySelectorAll(".mc-handle").map((h) => h.dataset.dir), ["e", "s", "se", "w", "n", "ne", "sw", "nw"]);
    const vg = v.doc.querySelector(".mc-gutter--v");
    assert.equal(vg.style.height, "12px");
    fire(v.win, vg, "mousedown", { clientX: 0, clientY: 0 });
    fire(v.win, v.doc, "mousemove", { clientX: 0, clientY: -50 });
    assert.equal(v.C.state.model.spacing, 0);
    fire(v.win, v.doc, "mouseup", {});
});

test("renderWarnings, fitCanvas and canvasScale edge cases", async () => {
    const s = setup();
    await containersMode(s);
    s.C.__eval("state.model.background = '#202020'");
    s.C.fitCanvas();
    assert.equal(s.$("mc-canvas").style.backgroundColor, "#202020");
    s.C.__eval("state.model.snap = 0");
    s.C.fitCanvas();
    assert.equal(s.$("mc-canvas").style.backgroundSize, "0 0");
    s.$("mc-warnings").remove();
    s.C.renderWarnings({ warnings: [] });
    s.$("mc-canvas")._rect = { width: 0 };
    assert.equal(s.C.canvasScale(), 1);
    s.C.__eval("state.model = null");
    assert.equal(s.C.canvasScale(), 1);
    assert.equal(s.C.layoutNow(), null);
    s.C.renderCanvas();
    s.C.fitCanvas();
    s.C.runMeasure();
});

/* ------------------------------------------------------------------ inspectors */

test("container inspector edits name, route, resolution, size, background, spacing, snap and enabled", async () => {
    const s = setup();
    await containersMode(s);
    const host = s.$("mc-inspector-host");
    const inputs = () => host.querySelectorAll("input");
    assert.equal(host.querySelector(".mc-url > span:not(.ss-ic)").textContent, "http://127.0.0.1:5000/main");
    const [name, route] = inputs();
    name.value = "  ";
    fire(s.win, name, "change");
    assert.equal(s.C.state.model.name, "Main", "blank names are ignored");
    name.value = "Renamed";
    fire(s.win, name, "change");
    route.value = " new_route ";
    fire(s.win, route, "change");
    assert.equal(s.C.state.model.route, "new_route");
    const [preset, bg] = host.querySelectorAll("select");
    assert.equal(preset.value, "1920x1080");
    preset.value = "1280x720";
    fire(s.win, preset, "change");
    await confirmDialog(s, false);    // GAP-6: make the boxes fit too? No.
    assert.deepEqual([s.C.state.model.width, s.C.state.model.height], [1280, 720]);
    const preset2 = host.querySelector("select");
    preset2.value = "0x0";
    fire(s.win, preset2, "change");
    assert.equal(s.C.state.model.width, 1280);
    const num = (label) => host.querySelectorAll(".ss-form-row").find((r) => r.querySelector("label").textContent === label).querySelector("input");
    num("Width").value = "";
    fire(s.win, num("Width"), "change");
    assert.equal(s.C.state.model.width, 1280, "empty keeps the size");
    num("Height").value = "800";
    fire(s.win, num("Height"), "change");
    assert.equal(s.C.state.model.height, 800);
    const bgSel = host.querySelectorAll("select")[1];
    bgSel.value = "custom";
    fire(s.win, bgSel, "change");
    assert.equal(s.C.state.model.background, "#111111");
    assert.ok(host.querySelector(".ss-color__swatch"));
    host.querySelectorAll("select")[1].value = "transparent";
    fire(s.win, host.querySelectorAll("select")[1], "change");
    assert.equal(s.C.state.model.background, "transparent");
    const range = host.querySelector('input[type="range"]');
    range.value = "250";
    fire(s.win, range, "change");
    assert.equal(s.C.state.model.spacing, 200);
    const spacingNum = host.querySelector('input[type="range"] + input');
    spacingNum.value = "15.6";
    fire(s.win, spacingNum, "change");
    assert.equal(s.C.state.model.spacing, 16);
    num("Snap grid (px)").value = "99";
    fire(s.win, num("Snap grid (px)"), "change");
    assert.equal(s.C.state.model.snap, 64);
    num("Snap grid (px)").value = "";
    fire(s.win, num("Snap grid (px)"), "change");
    assert.equal(s.C.state.model.snap, 0);
    const enabled = host.querySelector(".mc-check input");
    enabled.checked = false;
    fire(s.win, enabled, "change");
    assert.equal(s.C.state.model.enabled, false);
    assert.equal(s.C.state.model.name, "Renamed");
});

test("background swatch opens the colour picker and only commits opaque hex", async () => {
    const s = setup({ containers: { main: model({ background: "#000000" }) } });
    let opened = null;
    s.win.MycelianColorPicker = { open: (o) => { opened = o; }, swatchBackground: (v) => "sw:" + v };
    await containersMode(s);
    const swatch = s.doc.querySelector(".ss-color__swatch");
    swatch.click();
    assert.equal(opened.allowAlpha, false);
    assert.equal(opened.preferredFormat, "hex");
    opened.onInput("#ff0000");
    assert.equal(s.C.state.model.background, "#ff0000");
    assert.equal(swatch.querySelector(".ss-color__fill").style.background, "sw:#ff0000");
    opened.onCancel();
    assert.equal(s.C.state.model.background, "#000000");
    opened.onDone("rgba(1,2,3,0.5)");
    assert.equal(s.C.state.model.background, "#000000");
    opened.onDone("#00ff00");
    assert.equal(s.C.state.model.background, "#00ff00");
    assert.equal(s.C.state.dirty, true);
    opened.onDone("#000000");
    s.win.MycelianColorPicker = undefined;
    swatch.click();
});

async function selectSlot(s, id) {
    s.C.state.selectedId = id;
    s.C.renderAll();
    return s.$("mc-inspector-host");
}
const rowInput = (host, label, idx = 0) => host.querySelectorAll(".ss-form-row").filter((r) => r.querySelector("label").textContent === label)[idx].querySelector("input, select");
const check = (host, label) => host.querySelectorAll(".mc-check").find((r) => r.textContent === label).querySelector("input");

test("slot inspector: template, position/size, z, opacity and behaviour toggles", async () => {
    const s = setup({ containers: { main: model({ slots: [slot("a", { template: "missing_one" })] }) } });
    await containersMode(s);
    const host = await selectSlot(s, "a");
    const picker = rowInput(host, "Template");
    assert.equal(picker.options.at(-1).textContent, "missing_one (missing)");
    picker.value = "poll";
    fire(s.win, picker, "change");
    assert.equal(s.C.selectedSlot().template, "poll");
    const h2 = await selectSlot(s, "a");
    assert.equal(h2.querySelector(".mc-pct").textContent, "0% of canvas");
    const x = rowInput(h2, "X");
    x.value = "33.4";
    fire(s.win, x, "change");
    const w = rowInput(h2, "W");
    w.value = "-5";
    fire(s.win, w, "change");
    const y = rowInput(h2, "Y");
    y.value = "abc";
    fire(s.win, y, "change");
    assert.deepEqual([s.C.selectedSlot().x, s.C.selectedSlot().w, s.C.selectedSlot().y], [33, 1, 0]);
    rowInput(h2, "Z-order").value = "5.6";
    fire(s.win, rowInput(h2, "Z-order"), "change");
    rowInput(h2, "Opacity %").value = "150";
    fire(s.win, rowInput(h2, "Opacity %"), "change");
    assert.deepEqual([s.C.selectedSlot().z, s.C.selectedSlot().opacity], [6, 100]);
    for (const [label, key, want] of [["Visible", "visible", false], ["Lock position", "locked_position", true], ["Click-through", "pointer_events", false]]) {
        const box = check(h2, label);
        box.checked = !box.checked;
        fire(s.win, box, "change");
        assert.equal(s.C.selectedSlot()[key], want, label);
    }
});

test("slot inspector: padding uniform/split, fit and design size, audio", async () => {
    const s = setup();
    await containersMode(s);
    let host = await selectSlot(s, "a");
    rowInput(host, "Padding").value = "12";
    fire(s.win, rowInput(host, "Padding"), "change");
    assert.deepEqual(plain(s.C.selectedSlot().padding), { t: 12, r: 12, b: 12, l: 12 });
    host = await selectSlot(s, "a");
    const same = check(host, "Padding same on all sides");
    same.checked = false;
    fire(s.win, same, "change");
    host = s.$("mc-inspector-host");
    rowInput(host, "Left").value = "500";
    fire(s.win, rowInput(host, "Left"), "change");
    assert.equal(s.C.selectedSlot().padding.l, 400);
    host = await selectSlot(s, "a");
    assert.ok(rowInput(host, "Top"), "split view stays open");
    const same2 = check(host, "Padding same on all sides");
    same2.checked = true;
    fire(s.win, same2, "change");
    assert.deepEqual(plain(s.C.selectedSlot().padding), { t: 12, r: 12, b: 12, l: 12 });
    host = s.$("mc-inspector-host");
    const fit = rowInput(host, "Fit");
    fit.value = "scale";
    fire(s.win, fit, "change");
    host = s.$("mc-inspector-host");
    assert.equal(rowInput(host, "Design width").value, "400");
    rowInput(host, "Design width").value = "";
    fire(s.win, rowInput(host, "Design width"), "change");
    rowInput(host, "Design height").value = "720";
    fire(s.win, rowInput(host, "Design height"), "change");
    assert.deepEqual([s.C.selectedSlot().design_width, s.C.selectedSlot().design_height], [400, 720]);
    rowInput(host, "Design height").value = "";
    fire(s.win, rowInput(host, "Design height"), "change");
    assert.equal(s.C.selectedSlot().design_height, 300);
    const mute = check(host, "Mute audio");
    mute.checked = true;
    fire(s.win, mute, "change");
    rowInput(host, "Volume").value = "-3";
    fire(s.win, rowInput(host, "Volume"), "change");
    assert.deepEqual(plain(s.C.selectedSlot().audio), { muted: true, volume: 0 });
});

const SIZING = (host) => host.querySelector(".mc-size-cards");
const pickRole = (s, host, value) => {
    SIZING(host).querySelectorAll(".mc-size-card").find((b) => b.dataset.value === value).click();
    return s.$("mc-inspector-host");
};
const summary = (host) => host.querySelector(".mc-summary").textContent;
const tipOf = (el) => el.getAttribute("data-ss-tip") || el.title || "";

test("sizing: Fixed / Fits its content / Fills leftover space, pairing a neighbour into a new shared space", async () => {
    const s = setup({ containers: { main: model({ slots: [
        slot("ff7", { template: "ff7", y: 500, h: 300 }),
        slot("chat", { template: "chat", y: 100, h: 400 }),
        slot("far", { template: "alerts", x: 1500, y: 0, w: 300, h: 100 }),
    ] }) } });
    await containersMode(s);
    let host = await selectSlot(s, "ff7");
    assert.deepEqual(SIZING(host).querySelectorAll(".mc-size-card").map((b) => [b.dataset.value, b.classList.contains("is-on")]),
        [["fixed", true], ["fit", false], ["fill", false]]);
    assert.match(summary(host), /stays exactly where and how big you drew it/);
    host = pickRole(s, host, "fit");
    const ff7 = s.C.state.model.slots[0];
    const chat = s.C.state.model.slots[1];
    assert.deepEqual(plain(ff7.link), { id: "Space 1", axis: "vertical", role: "locked", when_empty: "collapse", min_px: 0, min_pct: 0, max_px: null, max_pct: null });
    assert.deepEqual(plain(chat.link), { id: "Space 1", axis: "vertical", role: "flexible", when_empty: "collapse", min_px: 0, min_pct: 0, max_px: null, max_pct: null });
    assert.match(host.querySelector(".mc-summary--note").textContent, /“chat” joined this shared space as “Fills leftover space”/);
    assert.match(summary(host), /“ff7” grows and shrinks with what it is showing.*When it shows nothing it closes\. “chat” gets the space it isn't using\./);
    assert.equal(s.C.state.dirty, true);
    // chat: the filler's own summary
    host = await selectSlot(s, "chat");
    assert.match(summary(host), /“chat” takes the space “ff7” isn't using\. When space is tight its picture is cropped/);
    // a box with nobody next to it starts its own space
    host = await selectSlot(s, "far");
    host = pickRole(s, host, "fill");
    assert.equal(s.C.state.model.slots[2].link.id, "Space 2");
    assert.match(summary(host), /“alerts” is the only box in this shared space, so it keeps the size you drew\./);
    // a box next to one already in a space joins it
    s.C.state.model.slots.push(slot("goal", { template: "poll", y: 900, h: 100 }));
    host = await selectSlot(s, "goal");
    host = pickRole(s, host, "fit");
    assert.equal(s.C.state.model.slots[3].link.id, "Space 1");
    // back to Fixed
    host = pickRole(s, host, "fixed");
    assert.equal(s.C.state.model.slots[3].link, null);
    // switching between the two flexible options keeps the space
    host = await selectSlot(s, "chat");
    pickRole(s, host, "fit");
    assert.equal(chat.link.role, "locked");
    assert.equal(chat.link.id, "Space 1");
    // clicking the option that is already on changes nothing
    const before = s.C.state.history.length;
    pickRole(s, s.$("mc-inspector-host"), "fit");
    assert.equal(s.C.state.history.length, before);
});

test("sizing: shared-space picker, direction, limits with px/% and when nothing shows", async () => {
    const link = (id, role, over = {}) => Object.assign({ id, axis: "vertical", role, when_empty: "collapse", min_px: 0, min_pct: 0, max_px: null, max_pct: null }, over);
    const s = setup({ containers: { main: model({ slots: [
        slot("a", { template: "ff7", y: 500, link: link("Space 1", "locked") }),
        slot("b", { template: "chat", y: 0, link: link("Space 1", "flexible") }),
        slot("c", { template: "poll", x: 1000, link: link("Side", "flexible", { axis: "horizontal" }) }),
    ] }) } });
    await containersMode(s);
    let host = await selectSlot(s, "a");
    const pick = host.querySelector(".mc-space-pick");
    assert.deepEqual(pick.options.map((o) => o.value), ["Space 1", "Side", "__new__"]);
    assert.match(pick.options[0].textContent, /Space 1 – chat/);
    assert.match(pick.options[1].textContent, /Side – poll/);
    const limit = (label) => host.querySelectorAll(".mc-limit").find((r) => r.querySelector("label").textContent === label);
    const setLimit = (label, value, unit) => {
        const row = limit(label);
        row.querySelector("input").value = value;
        if (unit) { row.querySelector("select").value = unit; }
        fire(s.win, row.querySelector(unit ? "select" : "input"), "change");
        host = s.$("mc-inspector-host");
    };
    const link0 = () => s.C.state.model.slots[0].link;
    setLimit("Never smaller than", "120");
    assert.equal(link0().min_px, 120);
    setLimit("Never smaller than", "25", "pct");
    assert.deepEqual([link0().min_px, link0().min_pct], [0, 25]);
    assert.equal(limit("Never smaller than").querySelector("select").value, "pct");
    setLimit("Never smaller than", "900", "pct");
    assert.equal(link0().min_pct, 100, "clamped");
    setLimit("Never bigger than", "400");
    assert.equal(link0().max_px, 400);
    setLimit("Never bigger than", "", "px");
    assert.equal(link0().max_px, null);
    setLimit("Never bigger than", "50", "pct");
    assert.deepEqual([link0().max_px, link0().max_pct], [null, 50]);
    assert.match(summary(host), /never past 50% of the space/);
    assert.match(summary(host), /closes down to 100% of the space/);
    rowInput(host, "When nothing shows").value = "keep";
    fire(s.win, rowInput(host, "When nothing shows"), "change");
    host = s.$("mc-inspector-host");
    assert.equal(link0().when_empty, "keep");
    assert.match(summary(host), /When it shows nothing it keeps its drawn size/);
    // direction changes the whole space
    rowInput(host, "Boxes stack").value = "horizontal";
    fire(s.win, rowInput(host, "Boxes stack"), "change");
    assert.deepEqual(s.C.state.model.slots.map((x) => x.link.axis), ["horizontal", "horizontal", "horizontal"]);
    host = s.$("mc-inspector-host");
    rowInput(host, "Boxes stack").value = "vertical";
    fire(s.win, rowInput(host, "Boxes stack"), "change");
    // move into another space (takes its direction) and into a brand-new one
    host = s.$("mc-inspector-host");
    host.querySelector(".mc-space-pick").value = "Side";
    fire(s.win, host.querySelector(".mc-space-pick"), "change");
    assert.deepEqual([link0().id, link0().axis], ["Side", "horizontal"]);
    host = s.$("mc-inspector-host");
    host.querySelector(".mc-space-pick").value = "__new__";
    fire(s.win, host.querySelector(".mc-space-pick"), "change");
    assert.equal(link0().id, "Space 2");
    // the filler has no "when nothing shows" or preview controls
    host = await selectSlot(s, "b");
    const labels = host.querySelectorAll(".ss-form-row").map((r) => r.querySelector("label").textContent);
    assert.equal(labels.includes("When nothing shows"), false);
    assert.equal(labels.includes("Pretend content is"), false);
    assert.match(tipOf(limit("Never bigger than")), /Leave empty/);
});

test("sizing: stack order buttons, and scale fit can't fit its content", async () => {
    const link = (role) => ({ id: "L", axis: "vertical", role, when_empty: "collapse", min_px: 0, min_pct: 0, max_px: null, max_pct: null });
    const s = setup({ containers: { main: model({ slots: [slot("a", { y: 0, link: link("locked") }), slot("b", { y: 500, link: link("flexible") }), slot("c", { x: 900, fit: "scale" })] }) } });
    await containersMode(s);
    let host = await selectSlot(s, "b");
    host.querySelectorAll("button").find((b) => b.textContent === "Move up in stack").click();
    assert.ok(s.C.state.model.slots[1].y < s.C.state.model.slots[0].y);
    host = s.$("mc-inspector-host");
    host.querySelectorAll("button").find((b) => b.textContent === "Move up in stack").click(); // already first
    host = s.$("mc-inspector-host");
    host.querySelectorAll("button").find((b) => b.textContent === "Move down in stack").click();
    assert.ok(s.C.state.model.slots[1].y > s.C.state.model.slots[0].y);
    s.C.state.model.slots[0].link = { id: "H", axis: "horizontal", role: "locked" };
    s.C.state.model.slots[1].link = { id: "H", axis: "horizontal", role: "flexible" };
    s.C.state.model.slots[0].x = 800;
    s.C.nudgeOrder(1);
    // re-packed: b takes a's old start, a follows after the same 400px gap
    assert.equal(s.C.selectedSlot().x, 800);
    assert.equal(s.C.state.model.slots[0].x, 0);
    host = await selectSlot(s, "c");
    const fit = SIZING(host).querySelectorAll(".mc-size-card").find((b) => b.dataset.value === "fit");
    assert.equal(fit.disabled, true);
    assert.match(tipOf(fit), /Scale from design size/);
    fit.click();
    assert.equal(s.C.state.model.slots[2].link, null);
    assert.equal(host.querySelectorAll("button").find((b) => b.textContent === "Move up in stack"), undefined, "no stack buttons outside a space");
    s.C.nudgeOrder(1);
});

test("simulate: per box and for all boxes; never saved, and saving keeps the preview", async () => {
    const link = (role) => ({ id: "L", axis: "vertical", role, when_empty: "collapse", min_px: 0, min_pct: 0, max_px: null, max_pct: null });
    const s = setup({ containers: { main: model({ height: 1000, slots: [
        slot("ff7", { template: "ff7", y: 600, h: 400, link: link("locked") }),
        slot("chat", { template: "chat", y: 0, h: 600, link: link("flexible") }),
    ] }) } });
    await containersMode(s);
    assert.equal(s.$("mc-simulate").disabled, false);
    assert.equal(s.$("mc-simulating").hidden, true);
    s.$("mc-simulate").value = "empty";
    fire(s.win, s.$("mc-simulate"), "change");
    assert.equal(slotEl(s, "ff7").style.height, "0px");
    assert.equal(slotEl(s, "chat").style.height, "1000px");
    assert.equal(s.$("mc-simulating").hidden, false);
    assert.match(s.$("mc-simulating").textContent, /ff7: Empty.*not saved/);
    assert.match(tagEl(s, "ff7").querySelector(".mc-badge").textContent, /pretend empty/);
    const host = await selectSlot(s, "ff7");
    const preview = host.querySelectorAll(".ss-form-row").find((r) => r.querySelector("label").textContent === "Pretend content is");
    assert.equal(preview.querySelector(".mc-seg__opt.is-on").dataset.value, "empty");
    preview.querySelectorAll(".mc-seg__opt").find((b) => b.dataset.value === "half").click();
    assert.equal(slotEl(s, "ff7").style.height, "200px");
    assert.equal(s.$("mc-simulate").value, "half");
    s.$("mc-simulate").value = "full";
    fire(s.win, s.$("mc-simulate"), "change");
    assert.equal(slotEl(s, "ff7").style.height, "400px");
    // a pretend size on a box that doesn't fit its content is ignored
    s.C.state.simulate.chat = "empty";
    s.C.renderCanvas();
    assert.equal(slotEl(s, "chat").style.height, "600px");
    assert.equal(s.$("mc-simulate").value, "full");
    delete s.C.state.simulate.chat;
    s.C.state.model.slots.push(slot("goal", { template: "poll", y: 1000, h: 100, link: link("locked") }));
    s.C.state.simulate.goal = "empty";
    s.C.renderCanvas();
    assert.equal(s.$("mc-simulate").value, "mixed");
    s.$("mc-btn-simulate-live").click();
    assert.deepEqual(plain(s.C.state.simulate), {});
    assert.equal(s.$("mc-simulating").hidden, true);
    // saving never sends pretend sizes, and the preview stays as it was (it is editor-only)
    s.C.state.simulate.ff7 = "empty";
    s.C.state.dirty = true;
    s.$("mc-btn-save").click();
    await settle();
    const sent = JSON.parse(s.fetch.calls.find((c) => c.url.endsWith("/containers/save")).init.body);
    assert.equal(JSON.stringify(sent).includes("simulate"), false);
    assert.deepEqual(plain(s.C.state.simulate), { ff7: "empty" });
    assert.equal(slotEl(s, "ff7").style.height, "0px");
    assert.equal(s.$("mc-simulate").value, "mixed", "goal (also fits its content) is still live");
    // a container with no fits-content boxes disables the menu
    s.C.state.model.slots.forEach((x) => { x.link = null; });
    s.C.renderCanvas();
    assert.equal(s.$("mc-simulate").disabled, true);
});

test("canvas indicators: shared space outline, badges, drawn-size ghost, minimum line, crop edge, flow arrow", async () => {
    const link = (role, over = {}) => Object.assign({ id: "Space 1", axis: "vertical", role, when_empty: "collapse", min_px: 0, min_pct: 0, max_px: null, max_pct: null }, over);
    const s = setup({ containers: { main: model({ height: 1000, slots: [
        slot("chat", { template: "chat", y: 100, h: 500, link: link("flexible", { min_px: 150 }) }),
        slot("ff7", { template: "ff7", y: 600, h: 300, link: link("locked") }),
        slot("title", { template: "title", y: 0, h: 80, x: 1000 }),
    ] }) } });
    await containersMode(s);
    s.C.state.simulate.ff7 = "half";
    s.C.renderCanvas();
    const space = s.doc.querySelector(".mc-space");
    assert.equal(space.getAttribute("data-label"), "Space 1 · top to bottom");
    assert.deepEqual([space.style.top, space.style.height, space.style.width], ["100px", "800px", "400px"]);
    const badge = (id) => tagEl(s, id).querySelector(".mc-badge");
    assert.ok(badge("chat").classList.contains("mc-badge--fill"));
    assert.ok(badge("ff7").classList.contains("mc-badge--fit"));
    assert.ok(badge("title").classList.contains("mc-badge--fixed"));
    assert.equal(badge("title").textContent, "Fixed");
    // ff7 at half (150px of 300): drawn-size ghost
    const ghost = s.doc.querySelector(".mc-designated");
    assert.equal(ghost.getAttribute("data-label"), "can grow to 300px (drawn size)");
    assert.equal(ghost.style.height, "300px");
    // chat (650px) is above its drawn 500px: min line, no crop
    assert.equal(s.doc.querySelector(".mc-min-line").getAttribute("data-label"), "min 150px");
    assert.equal(s.doc.querySelector(".mc-crop"), null);
    const arrow = s.doc.querySelector(".mc-flow");
    assert.equal(arrow.textContent, "↕");
    assert.match(arrow.getAttribute("aria-label"), /“chat” gets the room “ff7” isn't using/);
    // the marker lets clicks through, so the gap bar under it carries the tip
    assert.match(tipOf(s.doc.querySelector(".mc-gutter")), /“chat” gets the room “ff7” isn't using\. Drag to change the gap/);
    // ff7 full and chat drawn taller: chat squeezed below its drawn size -> crop edge
    s.C.state.simulate.ff7 = "full";
    s.C.state.model.slots[0].y = 0;
    s.C.state.model.slots[0].h = 700;
    s.C.renderCanvas();
    assert.equal(slotEl(s, "chat").style.height, "600px");
    assert.match(tipOf(s.doc.querySelector(".mc-crop")), /Cropped: 600px of the 700px it was drawn at/);
    assert.notEqual(s.$("mc-canvas").style.getPropertyValue("--mc-zoom"), "");
});

test("container inspector lists shared spaces: rename, show on canvas, stop sharing", async () => {
    const link = (role) => ({ id: "Space 1", axis: "vertical", role, when_empty: "collapse", min_px: 0, min_pct: 0, max_px: null, max_pct: null });
    const s = setup({ containers: { main: model({ slots: [slot("a", { template: "ff7", y: 500, link: link("locked") }), slot("b", { template: "chat", link: link("flexible") }), slot("c", { x: 900, link: Object.assign(link("flexible"), { id: "Other" }) })] }) } });
    await containersMode(s);
    const cards = () => s.$("mc-inspector-host").querySelectorAll(".mc-space-card");
    assert.equal(cards().length, 2);
    assert.equal(cards()[0].querySelector(".mc-space-card__detail").textContent, "chat (fills leftover) → ff7 (fits content) · top to bottom");
    const rename = (value) => {
        const input = cards()[0].querySelector("input");
        input.value = value;
        fire(s.win, input, "change");
    };
    rename("Other");
    assert.equal(s.C.state.model.slots[0].link.id, "Space 1", "duplicate name refused");
    assert.equal(s.notes.at(-1).title, "Pick another name");
    rename("a/b");
    rename("");
    assert.equal(s.C.state.model.slots[0].link.id, "Space 1");
    rename("Left column");
    assert.deepEqual(s.C.state.model.slots.slice(0, 2).map((x) => x.link.id), ["Left column", "Left column"]);
    cards()[0].querySelectorAll("button").find((b) => b.textContent === "Show on canvas").click();
    assert.deepEqual(plain(s.C.state.flagged), ["b", "a"]);
    assert.ok(slotEl(s, "b").classList.contains("is-flagged"));
    s.clock.tick(2500);
    assert.deepEqual(plain(s.C.state.flagged), []);
    s.C.state.selectedId = null;
    s.C.renderAll();
    s.C.state.simulate.a = "empty";
    cards()[0].querySelectorAll("button").find((b) => b.textContent === "Stop sharing").click();
    assert.deepEqual(s.C.state.model.slots.slice(0, 2).map((x) => x.link), [null, null]);
    assert.deepEqual(plain(s.C.state.simulate), {});
    s.C.state.model.slots[2].link = null;
    s.C.renderAll();
    assert.equal(cards().length, 0);
    assert.match(s.$("mc-inspector-host").textContent, /Select a box \(for example FF7\) and pick “Fits its content”/);
});

test("warnings name the shared space and a button points at the boxes", async () => {
    const link = (role, over = {}) => Object.assign({ id: "Space 1", axis: "vertical", role, when_empty: "collapse", min_px: 0, min_pct: 0, max_px: null, max_pct: null }, over);
    const s = setup({ containers: { main: model({ height: 1000, slots: [
        slot("a", { template: "alerts", y: 0, h: 200, link: link("flexible", { min_px: 900 }) }),
        slot("b", { template: "chat", y: 200, h: 200, link: link("flexible", { min_px: 900 }) }),
    ] }) } });
    await containersMode(s);
    const rows = s.$("mc-warnings").querySelectorAll(".mc-warning");
    assert.equal(rows.length, 1);
    assert.match(rows[0].textContent, /shared space “Space 1” need more room than the space has/);
    assert.equal(rows[0].querySelector("button").textContent, "Show boxes");
    rows[0].querySelector("button").click();
    assert.equal(s.C.state.selectedId, "a");
    assert.deepEqual(plain(s.C.state.flagged), ["a", "b"]);
});

test("slot inspector stacking buttons and removal", async () => {
    const s = setup();
    await containersMode(s);
    let host = await selectSlot(s, "a");
    host.querySelectorAll("button").find((b) => b.textContent === "Bring forward").click();
    assert.equal(s.C.selectedSlot().z, 2);
    host = s.$("mc-inspector-host");
    host.querySelectorAll("button").find((b) => b.textContent === "Send backward").click();
    assert.ok(s.C.selectedSlot().z < s.C.slotById("b").z, "under the other box again");
    host = s.$("mc-inspector-host");
    host.querySelector(".ss-btn--danger").click();
    assert.equal(s.C.state.model.slots.length, 1);
    assert.equal(s.C.state.selectedId, null);
    assert.equal(slotEl(s, "a"), null);
});

/* ------------------------------------------------------------------ palette */

test("palette search filters templates; click and drop add slots", async () => {
    const s = setup();
    await containersMode(s);
    const search = s.$("mc-template-search");
    search.value = "GIVE";
    fire(s.win, search, "input");
    assert.deepEqual(s.doc.querySelectorAll(".mc-template__name").map((n) => n.textContent), ["giveaway"]);
    const item = s.doc.querySelector(".mc-template");
    const dt = { data: {}, setData(k, v) { this.data[k] = v; }, getData(k) { return this.data[k] || ""; } };
    fire(s.win, item, "dragstart", { dataTransfer: dt });
    assert.equal(dt.data["text/plain"], "giveaway");
    fire(s.win, item, "click");
    assert.equal(s.C.state.model.slots.at(-1).template, "giveaway");
    assert.equal(s.C.state.selectedId, s.C.state.model.slots.at(-1).id);
    const canvas = s.$("mc-canvas");
    const over = fire(s.win, canvas, "dragover");
    assert.equal(over.defaultPrevented, true);
    fire(s.win, canvas, "drop", { dataTransfer: dt, clientX: 100, clientY: 52 });
    const added = s.C.state.model.slots.at(-1);
    assert.deepEqual([added.template, added.x, added.y], ["giveaway", 200, 100]);
    fire(s.win, canvas, "drop", { dataTransfer: { getData: () => "" } });
    assert.equal(s.C.state.model.slots.length, 4);
});

test("adding templates without a container asks to create one first", async () => {
    const s = setup({ containers: {} });
    await containersMode(s);
    s.doc.querySelector(".mc-template") && fire(s.win, s.doc.querySelector(".mc-template"), "click");
    fire(s.win, s.$("mc-canvas"), "drop", { dataTransfer: { getData: () => "poll" } });
    assert.deepEqual(s.notes.map((n) => n.title), ["Create a scene first", "Create a scene first"]);
});

/* ------------------------------------------------------------------ save / create / duplicate / delete */

test("save posts the model with the previous route and clears dirty state", async () => {
    const s = setup();
    await containersMode(s);
    s.C.commit(() => { s.C.state.model.route = "renamed"; });
    const told = [];
    s.doc.addEventListener("spore-studio:scene-renamed", (ev) => told.push(ev.detail.from + ">" + ev.detail.to));
    s.$("mc-btn-save").click();
    await settle();
    const post = s.fetch.calls.find((c) => c.url.endsWith("/containers/save"));
    const body = JSON.parse(post.body);
    assert.equal(body.previous_route, "main");
    assert.equal(body.container.route, "renamed");
    assert.equal(s.C.state.dirty, false);
    assert.equal(s.C.state.savedRoute, "renamed");
    assert.deepEqual(told, ["main>renamed"]);
    assert.ok(s.notes.some((n) => n.title === "Saved scene “/renamed”"));
});

test("edits made while a save is in flight stay unsaved", async () => {
    const s = setup({ saveReturn: { route: "server_route" } });
    await containersMode(s);
    s.C.commit(() => { s.C.state.model.name = "A"; });
    const p = s.C.saveCurrent();
    s.C.state.model.name = "B";
    await p;
    await settle();
    assert.equal(s.C.state.model.name, "B");
    assert.equal(s.C.state.model.route, "server_route");
    assert.equal(s.C.state.dirty, true);
});

test("save failures keep the edits and explain; list refresh failures after save notify", async () => {
    const s = setup({ saveFails: { status: 400, body: { error: "Route is taken" } } });
    await containersMode(s);
    await s.C.saveCurrent();
    assert.equal(s.notes.at(-1).title, "Couldn't save scene “/main”");
    assert.equal(s.notes.at(-1).message, "Route is taken Your changes are still in the editor.");
    assert.equal(s.notes.at(-1).hint, "Fix the problem, then click Save again.");
    const t = setup({ saveFails: new Error("offline") });
    await containersMode(t);
    await t.C.saveCurrent();
    assert.match(t.notes.at(-1).hint, /Mycelian is running/);
    const u = setup();
    await containersMode(u);
    u.fetch.on("/api/spore-studio/container-templates", { status: 500, body: {} });
    await u.C.saveCurrent();
    assert.equal(u.notes.at(-1).title, "Couldn't load your scenes");
    const none = setup();
    await none.C.saveCurrent();
});

test("Ctrl+S saves, Ctrl+Z / Ctrl+Shift+Z / Ctrl+Y undo and redo, Delete removes the selection", async () => {
    const s = setup();
    await containersMode(s);
    s.C.commit(() => { s.C.state.model.name = "X"; });
    fire(s.win, s.doc.body, "keydown", { key: "z", ctrlKey: true });
    assert.equal(s.C.state.model.name, "Main");
    fire(s.win, s.doc.body, "keydown", { key: "z", ctrlKey: true, shiftKey: true });
    assert.equal(s.C.state.model.name, "X");
    fire(s.win, s.doc.body, "keydown", { key: "z", metaKey: true });
    fire(s.win, s.doc.body, "keydown", { key: "y", metaKey: true });
    fire(s.win, s.doc.body, "keydown", { key: "Z", ctrlKey: true }); // Caps Lock: still undo
    assert.equal(s.C.state.model.name, "Main");
    fire(s.win, s.doc.body, "keydown", { key: "Z", ctrlKey: true, shiftKey: true });
    assert.equal(s.C.state.model.name, "X");
    fire(s.win, s.doc.body, "keydown", { key: "Delete" });
    assert.equal(s.C.state.model.slots.length, 2, "nothing selected");
    s.C.state.selectedId = "a";
    fire(s.win, s.$("mc-template-search"), "keydown", { key: "Backspace" });
    assert.equal(s.C.state.model.slots.length, 2, "typing in a field never deletes");
    fire(s.win, s.doc.body, "keydown", { key: "Backspace" });
    assert.equal(s.C.state.model.slots.length, 1);
    fire(s.win, s.doc.body, "keydown", { key: "s", ctrlKey: true });
    await settle();
    assert.ok(s.fetch.calls.some((c) => c.url.endsWith("/containers/save")));
    fire(s.win, s.doc.body, "keydown", { key: "q" });
    s.$("ss-mode-templates").click();
    await settle();
    const before = s.fetch.calls.length;
    fire(s.win, s.doc.body, "keydown", { key: "s", ctrlKey: true });
    assert.equal(s.fetch.calls.length, before, "shortcuts only work in container mode");
});

test("history keeps 50 snapshots and skips duplicates", async () => {
    const s = setup();
    await containersMode(s);
    s.C.pushHistory();
    s.C.pushHistory();
    assert.equal(s.C.state.history.length, 1);
    for (let i = 0; i < 60; i++) { s.C.commit(() => { s.C.state.model.spacing = i; }); }
    assert.equal(s.C.state.history.length, 50);
    s.C.__eval("state.model = null");
    s.C.pushHistory();
    s.C.undo();
    s.C.redo();
});

async function fillForm(s, values) {
    const overlay = s.doc.querySelector(".ss-create-overlay");
    const inputs = overlay.querySelectorAll("input, select");
    Object.entries(values).forEach(([i, v]) => { inputs[i].value = v; fire(s.win, inputs[i], "input"); });
    return overlay;
}

test("create: the route follows the name until edited; success loads the new container", async () => {
    const s = setup();
    await containersMode(s);
    s.$("mc-btn-create").click();
    let overlay = await fillForm(s, { 0: "Stream Layout" });
    const inputs = overlay.querySelectorAll("input");
    assert.equal(inputs[1].value, "stream_layout");
    inputs[1].value = "custom";
    fire(s.win, inputs[1], "input");
    inputs[0].value = "Other";
    fire(s.win, inputs[0], "input");
    assert.equal(inputs[1].value, "custom");
    overlay.querySelector("select").value = "1280x720";
    overlay.querySelector(".ss-btn--primary").click();
    await settle();
    const body = JSON.parse(s.fetch.calls.find((c) => c.url.endsWith("/containers/create")).body);
    assert.deepEqual(body, { name: "Other", route: "custom", width: 1280, height: 720 });
    assert.ok((s.doc.querySelector(".ss-create-overlay")) === null);
    assert.equal(s.notes.at(-1).title, "Created scene “/custom”");
    s.$("mc-btn-create").click();
    overlay = await fillForm(s, { 0: "Via enter" });
    overlay.querySelectorAll("input")[1].value = "";
    fire(s.win, overlay.querySelectorAll("input")[0], "keydown", { key: "Enter" });
    await settle();
    const last = JSON.parse(s.fetch.calls.filter((c) => c.url.endsWith("/containers/create")).at(-1).body);
    assert.equal(last.route, "via_enter", "empty route falls back to the suggestion");
    s.$("mc-btn-create").click();
    s.doc.querySelector(".ss-create-overlay .ss-btn:not(.ss-btn--primary)").click();
    assert.ok((s.doc.querySelector(".ss-create-overlay")) === null, "Cancel closes");
});

test("create: validation errors stay in the form, other failures also notify", async () => {
    const s = setup({ createReply: { status: 409, body: { error: "Route already used" } } });
    await containersMode(s);
    s.$("mc-btn-create").click();
    const overlay = await fillForm(s, { 0: "X" });
    fire(s.win, overlay.querySelectorAll("input")[1], "keydown", { key: "a" });
    overlay.querySelector(".ss-btn--primary").click();
    await settle();
    const err = overlay.querySelector(".ss-form-error");
    assert.equal(err.textContent, "Route already used");
    assert.equal(err.hidden, false);
    assert.ok(s.doc.querySelector(".ss-create-overlay"), "form stays open");
    const t = setup({ createReply: { status: 500, body: {} } });
    await containersMode(t);
    t.$("mc-btn-create").click();
    t.doc.querySelector(".ss-create-overlay .ss-btn--primary").click();
    await settle();
    assert.equal(t.doc.querySelector(".ss-form-error").textContent, "Couldn't create the scene.");
    assert.equal(t.notes.at(-1).title, "Couldn't create the scene");
    const u = setup();
    await containersMode(u);
    u.fetch.on("/api/spore-studio/container-templates", { status: 500, body: {} });
    u.$("mc-btn-create").click();
    u.doc.querySelector(".ss-create-overlay .ss-btn--primary").click();
    await settle();
    assert.ok((u.doc.querySelector(".ss-create-overlay")) === null, "created: the form closes even if the list reload fails");
    assert.equal(u.notes.at(-1).title, "Couldn't load your scenes");
});

test("create with unsaved edits asks first", async () => {
    const s = setup();
    await containersMode(s);
    s.C.commit(() => { s.C.state.model.name = "dirty"; });
    s.$("mc-btn-create").click();
    await confirmDialog(s, false);
    assert.equal(s.C.state.model.name, "dirty");
    s.$("mc-btn-create").click();
    await confirmDialog(s, true);
    assert.equal(s.C.state.model.name, "Main");
    assert.ok(s.doc.querySelector(".ss-create-overlay input"), "the create form opens");
});

test("duplicate needs a saved container and posts the new name and route", async () => {
    const s = setup();
    s.C.duplicateContainer();
    await containersMode(s);
    s.C.commit(() => { s.C.state.model.name = "dirty"; });
    s.$("mc-btn-duplicate").click();
    assert.equal(s.notes.at(-1).title, "Save this scene first");
    s.C.discardContainerEdits();
    s.$("mc-btn-duplicate").click();
    const overlay = s.doc.querySelector(".ss-create-overlay");
    assert.equal(overlay.querySelectorAll("input")[0].value, "Main copy");
    assert.equal(overlay.querySelectorAll("input")[1].value, "main_copy");
    overlay.querySelectorAll("input")[1].value = "";
    overlay.querySelector(".ss-btn--primary").click();
    await settle();
    const body = JSON.parse(s.fetch.calls.find((c) => c.url.endsWith("/containers/duplicate")).body);
    assert.deepEqual(body, { route: "main", name: "Main copy", new_route: "main_copy" });
    assert.equal(s.notes.at(-1).title, "Duplicated as “/main_copy”");
    const f = setup({ dupReply: { status: 400, body: { error: "Bad name" } } });
    await containersMode(f);
    f.$("mc-btn-duplicate").click();
    f.doc.querySelector(".ss-create-overlay .ss-btn--primary").click();
    await settle();
    assert.equal(f.doc.querySelector(".ss-form-error").textContent, "Bad name");
    const g = setup();
    await containersMode(g);
    g.fetch.on("/api/spore-studio/container-templates", { status: 500, body: {} });
    g.$("mc-btn-duplicate").click();
    g.doc.querySelector(".ss-create-overlay .ss-btn--primary").click();
    await settle();
    assert.equal(g.notes.at(-1).title, "Couldn't load your scenes");
});

test("delete confirms, deletes, then opens the next container or shows the empty state", async () => {
    const s = setup();
    s.C.deleteContainer();
    await containersMode(s);
    s.$("mc-btn-delete").click();
    await confirmDialog(s, false);
    assert.equal(s.fetch.calls.filter((c) => c.url.endsWith("/delete")).length, 0);
    s.$("mc-btn-delete").click();
    await confirmDialog(s, true);
    await settle();
    assert.deepEqual(JSON.parse(s.fetch.calls.find((c) => c.url.endsWith("/delete")).body), { route: "main" });
    assert.equal(s.notes.at(-1).title, "Deleted scene “/main”");
    const t = setup({ containers: { only: model({ route: "only" }) }, listReply: { containers: [] } });
    await containersMode(t);
    t.C.__eval("state.model = " + JSON.stringify(model({ route: "only" })) + "; state.savedRoute = 'only'");
    t.C.deleteContainerNow("only");
    await settle();
    assert.equal(t.C.state.model, null);
    assert.ok(t.doc.querySelector("#mc-inspector-host .ss-empty"));
    const f = setup({ deleteReply: { status: 500, body: {} } });
    await containersMode(f);
    f.C.deleteContainerNow("main");
    await settle();
    assert.equal(f.notes.at(-1).title, "Couldn't delete scene “/main”");
    const g = setup();
    await containersMode(g);
    g.fetch.on("/api/spore-studio/container-templates", { status: 500, body: {} });
    g.C.deleteContainerNow("main");
    await settle();
    assert.equal(g.notes.at(-1).title, "Couldn't load your scenes");
});

/* ------------------------------------------------------------------ preview, resize */

test("preview opens the draft URL, also for a scene that is off, and reports failures", async () => {
    const s = setup();
    s.$("mc-btn-preview").click();
    await containersMode(s);
    s.C.commit(() => { s.C.state.model.name = "draft"; });
    s.$("mc-btn-preview").click();
    await settle();
    assert.deepEqual(s.win.__opened.at(-1), ["/preview/main", "_blank"]);
    assert.equal(s.$("mc-dirty").textContent, "Unsaved changes (preview shows this draft)");
    assert.equal(JSON.parse(s.fetch.calls.find((c) => c.url.endsWith("/preview")).body).container.name, "draft");
    // The preview is a draft page: it works while the scene is off (no "Enabled" detour).
    s.C.state.model.enabled = false;
    s.$("mc-btn-preview").click();
    await settle();
    assert.equal(s.win.__opened.length, 2);
    assert.equal(JSON.parse(s.fetch.calls.filter((c) => c.url.endsWith("/preview")).at(-1).body).container.enabled, false);
    assert.ok(!s.notes.some((n) => /Turn the scene on/.test(n.title || "")));
    const f = setup({ previewReply: { status: 500, body: {} } });
    await containersMode(f);
    f.$("mc-btn-preview").click();
    await settle();
    assert.equal(f.notes.at(-1).title, "Couldn't open the preview");
    const clean = setup();
    await containersMode(clean);
    clean.$("mc-btn-preview").click();
    await settle();
    assert.equal(clean.$("mc-dirty").textContent, "");
});

test("window resize and the canvas ResizeObserver refit only in container mode; periodic measuring", async () => {
    const s = setup();
    s.$("mc-canvas-scroll")._rect = { width: 1000, height: 600 };
    s.win.dispatchEvent(new s.win.Event("resize"));
    assert.equal(s.$("mc-canvas").style.transform, "");
    await containersMode(s);
    s.win.dispatchEvent(new s.win.Event("resize"));
    assert.match(s.$("mc-canvas").style.transform, /^scale\(0\.5/);
    const obs = s.win.__observers.find((o) => o.targets.includes(s.$("mc-canvas-scroll")));
    obs.trigger();
    s.$("ss-mode-templates").click();
    obs.trigger();
    s.clock.tick(650);
    s.C.state.dragging = true;
    s.C.scheduleMeasure();
    s.C.runMeasure();
});

/* ------------------------------------------------------------------ bug-fix pass */

test("keyboard: dialogs, the tour and text fields keep their keys; toggles still undo; Caps Lock and non-Latin layouts", async () => {
    const s = setup();
    await containersMode(s);
    s.C.commit(() => { s.C.state.model.name = "X"; });
    // a dialog is open: no undo, no Delete
    s.C.state.selectedId = "a";
    s.win.SporeUI.confirm({ title: "Q", message: "M" });
    await settle();
    assert.equal(s.win.SporeUI.modalOpen(), true);
    fire(s.win, s.doc.body, "keydown", { key: "z", ctrlKey: true });
    fire(s.win, s.doc.body, "keydown", { key: "Backspace" });
    assert.equal(s.C.state.model.name, "X");
    assert.equal(s.C.state.model.slots.length, 2);
    s.doc.querySelector(".ss-create-overlay .ss-modal__foot button").click();
    await settle();
    // the tour is running
    s.doc.body.classList.add("ss-tour-running");
    fire(s.win, s.doc.body, "keydown", { key: "Delete" });
    assert.equal(s.C.state.model.slots.length, 2);
    s.doc.body.classList.remove("ss-tour-running");
    // a text field keeps its own undo; a checkbox / select / slider has none, so the container undoes
    const text = s.doc.createElement("input");
    s.doc.body.appendChild(text);
    const undoInText = fire(s.win, text, "keydown", { key: "z", ctrlKey: true });
    assert.equal(undoInText.defaultPrevented, false);
    assert.equal(s.C.state.model.name, "X");
    const box = s.doc.createElement("input");
    box.type = "checkbox";
    s.doc.body.appendChild(box);
    fire(s.win, box, "keydown", { key: "z", ctrlKey: true });
    assert.equal(s.C.state.model.name, "Main");
    fire(s.win, box, "keydown", { key: "Delete" });
    assert.equal(s.C.state.model.slots.length, 2, "Delete in a form control never removes a box");
    const editable = s.doc.createElement("div");
    editable.setAttribute("contenteditable", "true");
    s.doc.body.appendChild(editable);
    fire(s.win, editable, "keydown", { key: "y", ctrlKey: true });
    assert.equal(s.C.state.model.name, "Main", "contenteditable keeps its redo");
    // Russian layout: the key is a Cyrillic letter but the code is KeyZ / KeyY
    fire(s.win, s.doc.body, "keydown", { key: "н", code: "KeyY", ctrlKey: true });
    assert.equal(s.C.state.model.name, "X");
    fire(s.win, s.doc.body, "keydown", { key: "я", code: "KeyZ", ctrlKey: true });
    assert.equal(s.C.state.model.name, "Main");
    fire(s.win, s.doc.body, "keydown", { key: "Я", code: "KeyZ", ctrlKey: true, shiftKey: true });
    assert.equal(s.C.state.model.name, "X");
});

test("Ctrl/Cmd+S commits the field being typed in first, and never reaches the browser", async () => {
    const s = setup();
    await containersMode(s);
    const name = s.$("mc-inspector-host").querySelector("input[type=text]");
    name.focus();
    name.value = "Typed";
    name.addEventListener("blur", () => fire(s.win, name, "change"));
    const ev = fire(s.win, name, "keydown", { key: "s", metaKey: true });
    assert.equal(ev.defaultPrevented, true);
    await settle();
    const save = s.fetch.calls.find((c) => c.url.endsWith("/containers/save"));
    assert.equal(JSON.parse(save.body).container.name, "Typed");
    // Caps Lock / layout via code, and inside a dialog: prevented but no save
    const before = s.fetch.calls.length;
    s.win.SporeUI.confirm({ title: "Q", message: "M" });
    await settle();
    const inModal = fire(s.win, s.doc.body, "keydown", { key: "S", code: "KeyS", ctrlKey: true });
    assert.equal(inModal.defaultPrevented, true);
    await settle();
    assert.equal(s.fetch.calls.length, before);
});

test("arrow keys nudge the selected box (snap aware, one undo step), Escape deselects, Enter selects a focused box", async () => {
    const s = setup({ containers: { main: model({ snap: 0 }) } });
    await containersMode(s);
    const el = slotEl(s, "b");
    assert.equal(el.tabIndex, 0);
    el.focus();
    fire(s.win, el, "keydown", { key: "Enter" });
    assert.equal(s.C.state.selectedId, "b");
    fire(s.win, el, "keydown", { key: "ArrowRight" });
    fire(s.win, el, "keydown", { key: "ArrowDown", shiftKey: true });
    assert.deepEqual([s.C.selectedSlot().x, s.C.selectedSlot().y], [501, 10]);
    assert.equal(s.$("mc-dirty").textContent, "Unsaved changes");
    s.C.undo();
    assert.deepEqual([s.C.selectedSlot().x, s.C.selectedSlot().y], [500, 0], "one undo step for the burst");
    s.clock.tick(700);
    s.C.state.model.snap = 10;
    s.C.selectedSlot().x = 503;
    // SCENES-15: one pixel, as in the template editor; Shift goes to the next grid line.
    fire(s.win, el, "keydown", { key: "ArrowRight" });
    assert.equal(s.C.selectedSlot().x, 504, "one pixel, grid or not");
    fire(s.win, el, "keydown", { key: "ArrowRight", shiftKey: true });
    assert.equal(s.C.selectedSlot().x, 510, "next grid line");
    fire(s.win, el, "keydown", { key: "ArrowLeft", shiftKey: true });
    assert.equal(s.C.selectedSlot().x, 500);
    fire(s.win, el, "keydown", { key: "ArrowLeft", shiftKey: true });
    assert.equal(s.C.selectedSlot().x, 490);
    s.C.selectedSlot().locked_position = true;
    fire(s.win, el, "keydown", { key: "ArrowLeft" });
    assert.equal(s.C.selectedSlot().x, 490, "a locked box doesn't move");
    // forwarded from the Mycelian window's tab strip
    s.C.selectedSlot().locked_position = false;
    s.C.selectedSlot().y = 25;
    s.win.dispatchEvent(Object.assign(new s.win.Event("message"), { data: { source: "mycelian-host", type: "spore-nudge", key: "ArrowUp", shiftKey: false } }));
    assert.equal(s.C.selectedSlot().y, 24);
    fire(s.win, el, "keydown", { key: "Escape" });
    assert.equal(s.C.state.selectedId, null);
    // clicking the grey area around the canvas deselects too
    s.C.state.selectedId = "a";
    fire(s.win, s.$("mc-canvas-scroll"), "mousedown", { button: 0 });
    assert.equal(s.C.state.selectedId, null);
});

test("inspector values are clamped to what the server saves and written back", async () => {
    const s = setup();
    await containersMode(s);
    let host = s.$("mc-inspector-host");
    const width = rowInput(host, "Width");
    width.value = "10";
    fire(s.win, width, "change");
    assert.equal(s.C.state.model.width, 50);
    assert.equal(width.value, "50");
    width.value = "1280";
    fire(s.win, width, "change");
    const height = rowInput(host, "Height");
    height.value = "720";
    fire(s.win, height, "change");
    assert.equal(rowInput(host, "Resolution").value, "1280x720", "preset follows typed sizes");
    height.value = "99999";
    fire(s.win, height, "change");
    assert.equal(height.value, "4320");
    assert.equal(rowInput(host, "Resolution").value, "0x0");
    width.value = "";
    fire(s.win, width, "change");
    assert.equal(s.C.state.model.width, 1280, "empty keeps the old value");
    const snap = rowInput(host, "Snap grid (px)");
    snap.value = "100";
    fire(s.win, snap, "change");
    assert.equal(snap.value, "64");
    const route = rowInput(host, "Web address");
    route.value = "  obs_main ";
    fire(s.win, route, "change");
    assert.equal(route.value, "obs_main");
    assert.match(host.querySelector(".mc-url__text").textContent, /\/obs_main$/);
    host = await selectSlot(s, "a");
    const x = rowInput(host, "X");
    x.value = "99999";
    fire(s.win, x, "change");
    assert.equal(s.C.selectedSlot().x, 15360);
    assert.equal(x.value, "15360");
    assert.match(x.parentNode.querySelector(".mc-pct").textContent, /^1200% of canvas/);
    const w = rowInput(host, "W");
    w.value = "0";
    fire(s.win, w, "change");
    assert.equal(s.C.selectedSlot().w, 1);
    const y = rowInput(host, "Y");
    y.value = "-99999";
    fire(s.win, y, "change");
    assert.equal(s.C.selectedSlot().y, -4320);
    const z = rowInput(host, "Z-order");
    z.value = "1000";
    fire(s.win, z, "change");
    assert.equal(s.C.selectedSlot().z, 999);
    assert.equal(z.value, "999");
    host.querySelectorAll("button").find((b) => b.textContent === "Bring forward").click();
    assert.equal(s.C.selectedSlot().z, 999);
    // the template picker redraws the inspector heading
    host = s.$("mc-inspector-host");
    const picker = rowInput(host, "Template");
    picker.value = "poll";
    fire(s.win, picker, "change");
    assert.equal(s.doc.querySelector("#mc-inspector-host .mc-head .ss-elhead__id").textContent, "poll");
});

test("padding toggle only counts as a change when it changes the padding", async () => {
    const s = setup();
    await containersMode(s);
    const same = (on) => {
        const box = check(s.$("mc-inspector-host"), "Padding same on all sides");
        box.checked = on;
        fire(s.win, box, "change");
    };
    let host = await selectSlot(s, "a");
    same(false);
    assert.equal(s.C.state.history.length, 0);
    assert.equal(s.$("mc-dirty").textContent, "");
    host = s.$("mc-inspector-host");
    const top = rowInput(host, "Top");
    top.value = "12";
    fire(s.win, top, "change");
    same(true);
    host = s.$("mc-inspector-host");
    assert.equal(rowInput(host, "Padding").value, "12");
    same(false);
    same(true);
    assert.equal(s.C.state.history.length, 2, "untick / tick of matching values adds nothing");
});

test("pretend sizes are dropped when the box is removed or stops fitting its content", async () => {
    const link = (role) => ({ id: "L", axis: "vertical", role, when_empty: "collapse", min_px: 0, min_pct: 0, max_px: null, max_pct: null });
    const s = setup({ containers: { main: model({ slots: [slot("a", { y: 0, link: link("locked") }), slot("b", { y: 500, link: link("flexible") })] }) } });
    await containersMode(s);
    s.C.setSimulate("a", "empty");
    assert.equal(s.$("mc-simulating").hidden, false);
    s.C.commit(() => { s.C.state.model.slots[0].link.role = "flexible"; });
    assert.deepEqual(plain(s.C.state.simulate), {});
    assert.equal(s.$("mc-simulating").hidden, true);
    s.C.undo();
    s.C.setSimulate("a", "half");
    s.C.state.selectedId = "a";
    fire(s.win, s.doc.body, "keydown", { key: "Delete" });
    assert.deepEqual(plain(s.C.state.simulate), {});
    // a stale entry never shows on a box that doesn't fit its content
    s.C.undo();
    s.C.state.simulate.b = "full";
    s.C.renderCanvas();
    assert.equal(tagEl(s, "b").querySelector(".mc-badge").classList.contains("is-simulated"), false);
    s.C.state.simulate.a = "full";
    s.C.restore(JSON.stringify(Object.assign(JSON.parse(JSON.stringify(s.C.state.model)), { slots: [] })));
    assert.deepEqual(plain(s.C.state.simulate), {});
});

test("stack order re-packs boxes of different sizes so neither leaves the canvas", async () => {
    const link = (role) => ({ id: "L", axis: "vertical", role, when_empty: "collapse", min_px: 0, min_pct: 0, max_px: null, max_pct: null });
    const s = setup({ containers: { main: model({ height: 1080, slots: [slot("a", { y: 40, h: 600, link: link("flexible") }), slot("b", { y: 660, h: 380, link: link("locked") })] }) } });
    await containersMode(s);
    s.C.state.selectedId = "a";
    s.C.nudgeOrder(1);
    const [a, b] = s.C.state.model.slots;
    assert.deepEqual([b.y, a.y, a.y + a.h], [40, 440, 1040], "b first, same 20px gap, same bottom edge");
    s.C.nudgeOrder(-1);
    assert.deepEqual([a.y, b.y], [40, 660]);
    // overlapping boxes near the bottom edge stay on the canvas
    a.y = 700; a.h = 300; b.y = 800; b.h = 280;
    s.C.nudgeOrder(1);
    assert.ok(a.y + a.h <= 1080 && b.y >= 0, JSON.stringify([a.y, b.y]));
});

test("pairing a box only picks a neighbour that lines up, is near and has nothing in between", async () => {
    const s = setup({ containers: { main: model({ slots: [
        slot("giveaway", { x: 1420, y: 360, w: 440, h: 620 }),
        slot("bits", { x: 60, y: 960, w: 300, h: 55 }),
        slot("top", { x: 1420, y: 40, w: 440, h: 300 }),
    ] }) } });
    await containersMode(s);
    const m = s.C.state.model.slots;
    const near = s.C.stackNeighbour(m[0]);
    assert.equal(near.other.id, "top", "the box above in the same column");
    assert.equal(near.axis, "vertical");
    assert.equal(s.C.stackNeighbour(m[1]), null, "barely overlapping rows far apart don't pair");
    // a narrow box in the gap doesn't line up itself, but it stops the pair across it
    m.push(slot("mid", { x: 1300, y: 345, w: 160, h: 10 }));
    assert.equal(s.C.stackNeighbour(m[0]), null);
    m.pop();
    // too far apart
    m[2].y = 0; m[2].h = 20;
    assert.equal(s.C.stackNeighbour(m[0]), null);
});

test("deleting the last container clears the canvas and disables container buttons", async () => {
    const s = setup({ containers: { only: model({ route: "only" }) } });
    await containersMode(s);
    assert.equal(s.$("mc-btn-undo").disabled, true);
    s.C.commit(() => { s.C.state.model.name = "Y"; });
    assert.equal(s.$("mc-btn-undo").disabled, false);
    s.C.state.simulate.a = "empty";
    s.fetch.on("/api/spore-studio/containers", { containers: [] });
    s.C.deleteContainerNow("only");
    await settle();
    assert.equal(s.C.state.model, null);
    assert.equal(s.doc.querySelectorAll("#mc-canvas .mc-slot").length, 0);
    assert.equal(s.$("mc-warnings").hidden, true);
    assert.equal(s.$("mc-simulating").hidden, true);
    for (const id of ["mc-btn-duplicate", "mc-btn-delete", "mc-btn-save", "mc-btn-preview", "mc-btn-undo", "mc-btn-redo"]) {
        assert.equal(s.$(id).disabled, true, id);
    }
});

test("drops: only known templates, placed inside the canvas on the grid; click-to-add snaps too", async () => {
    const s = setup();
    await containersMode(s);
    const canvas = s.$("mc-canvas");
    fire(s.win, canvas, "drop", { dataTransfer: { getData: () => "hello world" }, clientX: 10, clientY: 10 });
    assert.equal(s.C.state.model.slots.length, 2, "arbitrary text is ignored");
    fire(s.win, canvas, "drop", { dataTransfer: { getData: () => "poll" }, clientX: 955, clientY: 535 });
    const added = s.C.state.model.slots.at(-1);
    assert.deepEqual([added.x, added.y, added.x + added.w <= 1920, added.y + added.h <= 1080], [960, 720, true, true]);
    s.C.state.model.snap = 7;
    s.doc.querySelectorAll(".mc-template").find((i) => i.textContent.includes("giveaway")).dispatchEvent(new s.win.MouseEvent("click", { bubbles: true }));
    const dbl = s.C.state.model.slots.at(-1);
    assert.deepEqual([dbl.x % 7, dbl.y % 7, dbl.w % 7, dbl.h % 7], [0, 0, 0, 0]);
    const search = s.$("mc-template-search");
    search.value = "zzz";
    fire(s.win, search, "input");
    assert.equal(s.doc.querySelector("#mc-template-list .mc-no-match").textContent, "No templates match “zzz”.");
});

test("locked boxes get no resize handles and can't be dragged; every other selected box gets all eight", async () => {
    const s = setup();
    await containersMode(s);
    s.C.state.selectedId = "a";
    s.C.state.model.slots[0].locked_position = true;
    s.C.renderCanvas();
    assert.equal(slotEl(s, "a").querySelectorAll(".mc-handle").length, 0);
    assert.match(tagEl(s, "a").querySelector(".mc-slot__label").textContent, /locked$/);
    s.C.startResize({ preventDefault() {}, clientX: 0, clientY: 0 }, "w");
    assert.equal(s.C.state.dragging, false);
    fire(s.win, slotEl(s, "a"), "mousedown", { button: 0, clientX: 0, clientY: 0 });
    fire(s.win, s.doc, "mousemove", { clientX: 40, clientY: 40 });
    fire(s.win, s.doc, "mouseup", {});
    assert.equal(s.C.state.model.slots[0].x, 0);
    assert.equal(s.notes.at(-1).title, "This box's position is locked");
});

test("Preview inside the app window asks the server to open the browser; entering containers closes the template preview", async () => {
    const s = setup();
    let closeAsked = 0;
    s.doc.addEventListener("spore-studio:close-preview", () => { closeAsked += 1; });
    await containersMode(s);
    assert.equal(closeAsked, 1);
    s.fetch.on("/api/spore-studio/containers/preview", { url: "/_spore_container_preview/tok123" });
    s.fetch.on("/api/spore-studio/containers/preview/open", { ok: true });
    s.win.top = {};
    const opened = s.win.__opened.length;
    s.$("mc-btn-preview").click();
    await settle();
    assert.equal(s.win.__opened.length, opened, "no window.open inside the app iframe");
    const call = s.fetch.calls.find((c) => c.url.endsWith("/preview/open"));
    assert.deepEqual(JSON.parse(call.body), { token: "tok123" });
    s.fetch.on("/api/spore-studio/containers/preview/open", { status: 500, body: { error: "No browser" } });
    s.$("mc-btn-preview").click();
    await settle();
    assert.match(s.notes.at(-1).message, /Paste this address .*\/_spore_container_preview\/tok123$/);
    // the discard prompt never says "/" for an empty route
    s.C.state.model.route = "";
    assert.equal(s.C.discardMessage(), "Your changes to “Main” haven't been saved.");
    s.C.state.model.name = "";
    assert.equal(s.C.discardMessage(), "Your changes to this scene haven't been saved.");
});

/* ------------------------------------------------------------------ Scenes polish: cards, click-to-add, tags, bottom bar */

test("sizing cards: a radio group with pictures, one tab stop, arrow keys pick the next card and skip a disabled one", async () => {
    const s = setup({ containers: { main: model({ slots: [slot("a", { template: "alerts" }), slot("c", { template: "chat", x: 900, fit: "scale" })] }) } });
    await containersMode(s);
    const host = await selectSlot(s, "a");
    const group = SIZING(host);
    assert.equal(group.getAttribute("role"), "radiogroup");
    assert.equal(group.getAttribute("aria-label"), "Sizing");
    const cards = () => SIZING(s.$("mc-inspector-host")).querySelectorAll(".mc-size-card");
    assert.deepEqual(cards().map((b) => [b.dataset.value, b.getAttribute("role"), b.getAttribute("aria-checked"), b.tabIndex, b.querySelector(".mc-size-card__name").textContent, !!b.querySelector("svg.mc-pic")]), [
        ["fixed", "radio", "true", 0, "Fixed size", true],
        ["fit", "radio", "false", -1, "Fits its content", true],
        ["fill", "radio", "false", -1, "Fills leftover space", true],
    ]);
    assert.match(tipOf(cards()[2]), /Gets whatever room/);
    const a = s.C.state.model.slots[0];
    const at = [a.x, a.y];
    // Right arrow: Fits its content (link.role "locked"); focus follows; the box isn't nudged.
    const ev = fire(s.win, cards()[0], "keydown", { key: "ArrowRight" });
    assert.equal(ev.defaultPrevented, true);
    assert.equal(a.link.role, "locked");
    assert.deepEqual([a.x, a.y], at);
    assert.equal(s.doc.activeElement, cards()[1]);
    assert.deepEqual(cards().map((b) => b.getAttribute("aria-checked")), ["false", "true", "false"]);
    assert.deepEqual(cards().map((b) => b.tabIndex), [-1, 0, -1]);
    fire(s.win, cards()[1], "keydown", { key: "ArrowDown" });
    assert.equal(a.link.role, "flexible");
    // Wraps around back to Fixed (no link).
    fire(s.win, cards()[2], "keydown", { key: "ArrowRight" });
    assert.equal(a.link, null);
    fire(s.win, cards()[0], "keydown", { key: "ArrowUp" });
    assert.equal(a.link.role, "flexible");
    // Other keys are left alone.
    assert.equal(fire(s.win, cards()[2], "keydown", { key: "x" }).defaultPrevented, false);
    // A scaled box can't fit its content: the arrow skips that card.
    await selectSlot(s, "c");
    assert.equal(cards()[1].disabled, true);
    fire(s.win, cards()[0], "keydown", { key: "ArrowRight" });
    assert.equal(s.C.state.model.slots[1].link.role, "flexible");
});

test("library cards use the template editor's kind words (Alert / Overlay / Legacy / Built-in)", async () => {
    const s = setup({
        models: { poll: { alert_system: "instant", design: { width: 460, height: 480 } }, giveaway: { alert_system: "queue", design: { width: 800, height: 200 } } },
        beforeInit: (win) => { loadScript(win, "assets/default_assets/spore_studio/studio_shell.js"); },
    });
    assert.equal(typeof s.win.SporeStudioShell.templateKind, "function");
    await containersMode(s);
    await settle();
    const card = (name) => s.doc.querySelectorAll(".mc-template").find((i) => i.dataset.name === name);
    assert.equal(card("poll").querySelector(".mc-template__meta").textContent, "Overlay · 460×480");
    assert.equal(card("giveaway").querySelector(".mc-template__meta").textContent, "Alert · 800×200");
    assert.equal(card("chat").querySelector(".mc-template__meta").textContent, "Legacy");
    assert.equal(card("alerts").querySelector(".mc-template__meta").textContent, "Built-in");
    assert.equal(card("poll").getAttribute("aria-label"), "Add poll to the scene (Overlay template)");
    // The search finds them by that word too.
    s.$("mc-template-search").value = "overlay";
    fire(s.win, s.$("mc-template-search"), "input");
    assert.deepEqual(s.doc.querySelectorAll(".mc-template").map((i) => i.dataset.name), ["poll"]);
    // VN6: the ⌘K palette asks the same word through the facade.
    assert.deepEqual(["poll", "giveaway", "chat", "alerts"].map((n) => s.win.MycelianContainerEditor.kindWord(n)), ["Overlay", "Alert", "Legacy", "Built-in"]);
});

test("VN7: the facade's confirmDiscard asks the scene's own question (for ⋯ Reload from disk)", async () => {
    const s = setup();
    await containersMode(s);
    const asked = s.win.MycelianContainerEditor.confirmDiscard();
    await settle();
    assert.match(s.doc.querySelector(".ss-create-overlay").textContent, /Discard unsaved scene changes\?.*Your changes to \/main haven't been saved\./);
    await confirmDialog(s, true);
    assert.equal(await asked, true);
});

test("click-to-add: template size from its design, a free spot that overlaps nothing, In scene chip, Enter keeps focus", async () => {
    const s = setup({ models: { poll: { design: { width: 460, height: 480 } } } });
    await containersMode(s);
    await settle();
    assert.deepEqual(plain(s.C.state.sizes), { poll: { w: 460, h: 480 }, giveaway: null, alerts: null, chat: null });
    const card = (name) => s.doc.querySelectorAll(".mc-template").find((i) => i.dataset.name === name);
    assert.equal(card("poll").querySelector(".mc-template__meta").textContent, "Spore · 460×480");
    assert.equal(card("giveaway").querySelector(".mc-template__meta").textContent, "Spore");
    assert.equal(card("chat").querySelector(".mc-template__meta").textContent, "Legacy");
    assert.equal(card("alerts").dataset.kind, "builtin");
    assert.ok(card("alerts").querySelector(".mc-template__used"), "alerts is already in the scene");
    assert.equal(card("poll").querySelector(".mc-template__used"), null);
    fire(s.win, card("poll"), "click");
    const added = s.C.state.model.slots.at(-1);
    assert.deepEqual([added.template, added.w, added.h], ["poll", 460, 480]);
    const overlaps = (p, q) => p.x < q.x + q.w && p.x + p.w > q.x && p.y < q.y + q.h && p.y + p.h > q.y;
    assert.equal(s.C.state.model.slots.slice(0, -1).some((o) => overlaps(o, added)), false);
    assert.deepEqual([added.x, added.y], [920, 20]);
    assert.equal(s.C.state.selectedId, added.id);
    assert.ok(card("poll").querySelector(".mc-template__used"), "In scene chip after adding");
    assert.equal(s.C.state.dirty, true);
    // Enter on a focused card adds too, and focus stays on that card after the list redraws.
    card("giveaway").focus();
    const enter = fire(s.win, card("giveaway"), "keydown", { key: "Enter" });
    assert.equal(enter.defaultPrevented, true);
    const second = s.C.state.model.slots.at(-1);
    assert.equal(second.template, "giveaway");
    assert.equal(s.C.state.model.slots.slice(0, -1).some((o) => overlaps(o, second)), false);
    assert.equal(s.doc.activeElement, card("giveaway"));
    // One undo step per add.
    s.C.undo();
    assert.equal(s.C.state.model.slots.at(-1).template, "poll");
    // A full scene falls back to a cascade that stays inside it.
    s.C.state.model.slots = [slot("big", { w: 1920, h: 1080 })];
    const spot = s.C.freeSpot(400, 300);
    assert.ok(spot.x + 400 <= 1920 && spot.y + 300 <= 1080);
});

test("click-to-add in a narrow window closes the floating library", async () => {
    const s = setup();
    await containersMode(s);
    s.$("ss-root").classList.add("ss-root--narrow");
    const close = s.doc.querySelector("#mc-library [data-panel-close]");
    assert.ok(close, "library has a close button");
    let closed = 0;
    close.addEventListener("click", () => { closed += 1; });
    fire(s.win, s.doc.querySelectorAll(".mc-template")[0], "click");
    assert.equal(closed, 1);
    s.$("ss-root").classList.remove("ss-root--narrow");
    fire(s.win, s.doc.querySelectorAll(".mc-template")[0], "click");
    assert.equal(closed, 1);
});

test("name tags: a layer above the boxes; crowded tags shorten or tuck away, hovering peeks, pressing a tag picks its box", async () => {
    const s = setup({ containers: { main: model({ slots: [
        slot("a", { template: "alerts", z: 5 }), slot("b", { template: "chat", x: 500, z: 2 }), slot("c", { template: "poll", x: 900, z: 3 }),
        slot("d", { template: "giveaway", x: 1300, z: 4 }), slot("e", { template: "chat", y: 600, z: 1 }),
    ] }) } });
    await containersMode(s);
    s.C.state.selectedId = "a";
    s.C.renderAll();
    const layer = s.doc.querySelector("#mc-canvas > .mc-tags");
    assert.ok(layer, "tag layer drawn");
    assert.equal(layer.children.length, 5);
    assert.equal(slotEl(s, "a").querySelector(".mc-slot__tag"), null, "tags no longer live inside the boxes");
    assert.ok(tagEl(s, "a").classList.contains("is-selected"));
    assert.equal(tagEl(s, "a").querySelector(".mc-slot__label").textContent, "alerts");
    assert.equal(tagEl(s, "a").getAttribute("aria-hidden"), "true", "the box itself carries the name for screen readers");
    // y = 0 is too close to the top for a tag above the box.
    assert.ok(tagEl(s, "a").classList.contains("is-inside"));
    // Fake layout: a and b's tags collide; c's tag covers box d (which doesn't touch c);
    // e is a big background box behind everything, which never counts.
    const R = (left, top, width, height) => ({ left, top, width, height });
    slotEl(s, "a")._rect = R(0, 100, 100, 50); tagEl(s, "a")._rect = R(0, 70, 80, 20);
    slotEl(s, "b")._rect = R(60, 160, 100, 50); tagEl(s, "b")._rect = R(60, 75, 80, 20);
    slotEl(s, "c")._rect = R(400, 100, 100, 50); tagEl(s, "c")._rect = R(400, 70, 80, 20);
    slotEl(s, "d")._rect = R(400, 50, 100, 30); tagEl(s, "d")._rect = R(400, 20, 80, 20);
    slotEl(s, "e")._rect = R(0, 0, 2000, 2000); tagEl(s, "e")._rect = R(0, -30, 80, 20);
    s.C.declutterTags(layer);
    const cls = (id) => ["is-compact", "is-tucked"].filter((c) => tagEl(s, id).classList.contains(c)).join(" ");
    assert.deepEqual(["a", "b", "c", "d", "e"].map(cls), ["", "is-compact is-tucked", "is-compact is-tucked", "", ""]);
    // Hovering or focusing a box shows its whole tag.
    fire(s.win, slotEl(s, "b"), "mouseenter");
    assert.ok(tagEl(s, "b").classList.contains("is-peek"));
    fire(s.win, slotEl(s, "b"), "mouseleave");
    assert.equal(tagEl(s, "b").classList.contains("is-peek"), false);
    slotEl(s, "c").focus();
    assert.ok(tagEl(s, "c").classList.contains("is-peek"));
    // Pressing a tag selects (and starts dragging) its box.
    fire(s.win, tagEl(s, "d"), "mousedown", { button: 0, clientX: 410, clientY: 30 });
    fire(s.win, s.doc, "mouseup");
    assert.equal(s.C.state.selectedId, "d");
    assert.ok(tagEl(s, "d").classList.contains("is-selected"));
    // A removed box takes its tag with it.
    s.C.state.model.slots = s.C.state.model.slots.filter((x) => x.id !== "e");
    s.C.renderCanvas();
    assert.equal(tagEl(s, "e"), null);
    assert.equal(s.doc.querySelectorAll("#mc-canvas > .mc-tags").length, 1);
});

test("bottom bar: pretend segments follow the Fits-its-content boxes; zoom buttons, percentage and Fit", async () => {
    const link = (id, role) => ({ id, axis: "vertical", role, when_empty: "collapse", min_px: 0, min_pct: 0, max_px: null, max_pct: null });
    const s = setup({ containers: { main: model({ slots: [slot("a", { template: "alerts" }), slot("b", { template: "chat", x: 500 })] }) } });
    await containersMode(s);
    const segs = () => s.$("mc-simulate-seg").querySelectorAll("[data-sim]");
    assert.deepEqual(segs().map((b) => b.getAttribute("data-sim")), ["live", "empty", "half", "full"]);
    assert.equal(s.$("mc-simulate-label").textContent, "Pretend content is");
    // No box fits its content: nothing to pretend.
    assert.ok(s.$("mc-simulate-seg").classList.contains("is-disabled"));
    assert.ok(segs().every((b) => b.disabled));
    assert.match(tipOf(s.doc.querySelector(".mc-simulate")), /Only for boxes set to “Fits its content”/);
    s.C.state.model.slots[0].link = link("S", "locked");
    s.C.state.model.slots[1].link = link("S", "locked");
    s.C.renderAll();
    assert.equal(segs()[0].disabled, false);
    assert.deepEqual(segs().map((b) => b.getAttribute("aria-checked")), ["true", "false", "false", "false"]);
    segs()[1].click();
    assert.deepEqual(plain(s.C.state.simulate), { a: "empty", b: "empty" });
    assert.deepEqual(segs().map((b) => b.classList.contains("is-on")), [false, true, false, false]);
    assert.equal(s.C.state.dirty, false, "pretending is not an edit");
    // Different pretend sizes per box: no segment is on.
    s.C.state.simulate.b = "full";
    s.C.renderAll();
    assert.ok(s.$("mc-simulate-seg").classList.contains("is-mixed"));
    assert.ok(segs().every((b) => !b.classList.contains("is-on")));
    segs()[0].click();
    assert.deepEqual(plain(s.C.state.simulate), {});
    // Zoom (a 992×572 view fits the 1920×1080 scene at 50%).
    s.$("mc-canvas-scroll")._rect = { left: 0, top: 0, width: 992, height: 572 };
    s.C.renderCanvas();
    const fit = s.C.fitScale();
    assert.equal(fit, 0.5);
    assert.equal(s.$("mc-zoom-value").textContent, Math.round(fit * 100) + "%");
    assert.equal(s.$("mc-zoom-fit").getAttribute("aria-pressed"), "true");
    // − and + use the template canvas's zoom steps (so 100% can be reached); the fit zoom is a step too.
    s.$("mc-zoom-in").click();
    assert.equal(s.C.state.zoom, 0.67);
    assert.equal(s.$("mc-zoom-value").textContent, "67%");
    assert.equal(s.$("mc-zoom-fit").getAttribute("aria-pressed"), "false");
    assert.equal(s.$("mc-canvas").style.transform, "scale(" + s.C.state.zoom + ")");
    s.$("mc-zoom-out").click();
    assert.equal(s.C.state.zoom, null, "back at the fit size means Fit again");
    s.$("mc-zoom-out").click();
    assert.equal(s.C.state.zoom, 0.33);
    // The percentage is a button: back to 100%.
    assert.equal(s.$("mc-zoom-value").tagName, "BUTTON");
    s.$("mc-zoom-value").click();
    assert.equal(s.C.state.zoom, 1);
    assert.equal(s.$("mc-zoom-value").textContent, "100%");
    s.$("mc-zoom-in").click();
    assert.equal(s.C.state.zoom, 1.25);
    s.C.setZoom(10);
    assert.equal(s.C.state.zoom, 4);
    assert.equal(s.$("mc-zoom-in").disabled, true);
    s.$("mc-zoom-fit").click();
    assert.equal(s.C.state.zoom, null);
    // Ctrl/Cmd + and - step, Ctrl/Cmd 0 is 100%, Shift+1 fits.
    fire(s.win, s.win, "keydown", { key: "=", code: "Equal", ctrlKey: true });
    assert.equal(s.C.state.zoom, 0.67);
    fire(s.win, s.win, "keydown", { key: "0", code: "Digit0", metaKey: true });
    assert.equal(s.C.state.zoom, 1);
    fire(s.win, s.win, "keydown", { key: "-", code: "Minus", ctrlKey: true });
    assert.equal(s.C.state.zoom, 0.75);
    fire(s.win, s.doc.body, "keydown", { key: "!", code: "Digit1", shiftKey: true });
    assert.equal(s.C.state.zoom, null);
    // Ctrl/Cmd + wheel zooms at the pointer, gently: a trackpad's small steps don't fly off.
    const wheel = fire(s.win, s.$("mc-canvas-scroll"), "wheel", { deltaY: -100, ctrlKey: true });
    assert.equal(wheel.defaultPrevented, true);
    assert.ok(Math.abs(s.C.state.zoom - fit * Math.exp(0.2)) < 1e-9);
    s.C.setZoom(null);
    for (let i = 0; i < 12; i++) { fire(s.win, s.$("mc-canvas-scroll"), "wheel", { deltaY: -3, ctrlKey: true }); }
    assert.ok(s.C.state.zoom > fit && s.C.state.zoom < 0.55, "12 small pinch steps: " + s.C.state.zoom);
    // A WebKit pinch (gesture events) zooms from where it started; wheel events meanwhile are ignored.
    s.C.setZoom(null);
    fire(s.win, s.$("mc-canvas-scroll"), "gesturestart", {});
    fire(s.win, s.$("mc-canvas-scroll"), "gesturechange", { scale: 2 });
    assert.equal(s.C.state.zoom, 1);
    const during = fire(s.win, s.$("mc-canvas-scroll"), "wheel", { deltaY: -100, ctrlKey: true });
    assert.equal(during.defaultPrevented, true);
    assert.equal(s.C.state.zoom, 1);
    fire(s.win, s.$("mc-canvas-scroll"), "gestureend", {});
    const plainWheel = fire(s.win, s.$("mc-canvas-scroll"), "wheel", { deltaY: -100 });
    assert.equal(plainWheel.defaultPrevented, false);
    // Placeholders button says whether it is on.
    s.$("mc-btn-placeholders").click();
    assert.equal(s.$("mc-btn-placeholders").getAttribute("aria-pressed"), "true");
});

test("scene settings: copy the address; box header: Edit template opens it in the template editor", async () => {
    const s = setup({ containers: { main: model({ slots: [slot("a", { template: "giveaway" })] }) } });
    await containersMode(s);
    const host = s.$("mc-inspector-host");
    assert.equal(host.querySelector(".mc-head .ss-elhead__id").textContent, "Main");
    host.querySelector(".mc-url__copy").click();
    await settle();
    const url = s.win.location.origin + "/main";
    assert.equal(host.querySelector(".mc-url__text").textContent, url);
    assert.deepEqual(s.win.navigator.clipboard.written.slice(-1), [url]);
    assert.equal(s.notes.at(-1).title, "Address copied");
    // No template editor entry for the template: no button.
    let box = await selectSlot(s, "a");
    assert.match(box.querySelector(".mc-head").textContent, /Box in Main/);
    assert.equal(box.querySelector(".mc-head__edit"), null);
    const select = s.$("ss-template-select");
    ["poll", "giveaway"].forEach((name) => {
        const opt = s.doc.createElement("option");
        opt.value = name;
        opt.textContent = name;
        select.appendChild(opt);
    });
    select.value = "poll";
    let changed = 0;
    select.addEventListener("change", () => { changed += 1; });
    box = await selectSlot(s, "a");
    box.querySelector(".mc-head__edit").click();
    await settle();
    assert.equal(s.C.state.mode, "templates");
    assert.equal(select.value, "giveaway");
    assert.equal(changed, 1);
});

test("SC18: the ⌘K palette's view of a scene: boxes front first, pick one, open a settings section at a field", async () => {
    const s = setup({ containers: { main: model({ slots: [slot("a", { template: "alerts", z: 1 }), slot("b", { template: "chat", x: 500, z: 2 })] }) } });
    const api = s.win.MycelianContainerEditor;
    assert.equal(api.boxes(), null, "not in Scenes: nothing to list");
    await containersMode(s);
    assert.deepEqual(plain(api.boxes()), [
        { id: "b", name: "chat", sizing: "Fixed size", selected: false },
        { id: "a", name: "alerts", sizing: "Fixed size", selected: false },
    ]);
    assert.equal(api.selectBox("b"), true);
    assert.equal(s.C.state.selectedId, "b");
    assert.equal(s.doc.activeElement, slotEl(s, "b"), "the keyboard is on the box");
    assert.equal(api.selectBox("nope"), false);

    // a box section keeps the box; a scene section shows the scene's settings
    assert.equal(api.openSection("position"), true);
    assert.equal(s.C.state.selectedId, "b");
    assert.equal(s.doc.activeElement.tagName, "SUMMARY");
    assert.ok(s.doc.activeElement.closest('[data-mc-section="position"]').hasAttribute("open"));
    assert.equal(api.openSection("canvas", "Background"), true);
    assert.equal(s.C.state.selectedId, null);
    assert.equal(s.doc.activeElement.tagName, "SELECT");
    assert.ok(s.doc.activeElement.closest('[data-mc-section="canvas"]'));
    assert.equal(api.openSection("canvas", "Snap grid (px)"), true);
    assert.equal(s.doc.activeElement.type, "number");
    assert.equal(api.openSection("general", "Scene is on"), true);
    assert.equal(s.doc.activeElement.type, "checkbox");
});

/* ------------------------------------------------------------------ QA fixes (home bundle) */

test("setMode resolves whether the mode changed (Keep editing: false); currentRoute names the open scene", async () => {
    const s = setup();
    const api = s.win.MycelianContainerEditor;
    assert.equal(api.currentRoute(), "");
    assert.equal(await api.setMode("containers"), true);
    await settle();
    assert.equal(api.currentRoute(), "main");
    s.C.commit(() => { s.C.state.model.name = "Edited"; });
    const kept = api.setMode("templates");
    await confirmDialog(s, false);
    assert.equal(await kept, false);
    assert.equal(s.C.state.mode, "containers");
    const left = api.setMode("templates");
    await confirmDialog(s, true);
    assert.equal(await left, true);
    assert.equal(s.C.state.mode, "templates");
});

test("SC17: ?scene=<route> starts in Scenes with that scene, once (the address drops it)", async () => {
    const s = setup({ url: "http://127.0.0.1:5000/spore-studio?template=poll&scene=side" });
    s.clock.tick(10);
    await settle(30);
    assert.equal(s.C.state.mode, "containers");
    assert.equal(s.C.state.model.route, "side");
    const last = s.win.history._stack[s.win.history._stack.length - 1];
    assert.deepEqual([last[0], last[2]], ["replace", "/spore-studio?template=poll"]);
    const t = setup({ url: "http://127.0.0.1:5000/spore-studio?scene=nope" });
    t.clock.tick(10);
    await settle(30);
    assert.equal(t.C.state.model.route, "main", "an unknown scene opens the first one");
});

/* ------------------------------------------------------------------ QA fix round (scenes) */

const chipOn = (s, name) => !!s.doc.querySelector('#mc-template-list .mc-template[data-name="' + name + '"] .mc-template__used');

test("SC1: the library's In scene chips follow drops, Delete, Remove from scene and a template swap", async () => {
    const s = setup();
    await containersMode(s);
    assert.deepEqual(["alerts", "chat", "poll"].map((n) => chipOn(s, n)), [true, true, false]);
    // Drag-add from the library.
    fire(s.win, s.$("mc-canvas"), "drop", { clientX: 10, clientY: 10, dataTransfer: { getData: () => "poll" } });
    assert.equal(chipOn(s, "poll"), true, "drop adds the chip");
    // Delete key.
    s.C.state.selectedId = "a";
    fire(s.win, s.doc.body, "keydown", { key: "Delete" });
    assert.equal(chipOn(s, "alerts"), false, "Delete removes the chip");
    // Remove from scene.
    let host = await selectSlot(s, "b");
    host.querySelectorAll("button").find((b) => /Remove from scene/.test(b.textContent)).click();
    assert.equal(chipOn(s, "chat"), false, "Remove from scene removes the chip");
    // Template swap.
    const added = s.C.state.model.slots.find((x) => x.template === "poll");
    host = await selectSlot(s, added.id);
    const picker = rowInput(host, "Template");
    picker.value = "giveaway";
    fire(s.win, picker, "change");
    assert.deepEqual(["poll", "giveaway"].map((n) => chipOn(s, n)), [false, true]);
    // Undo brings the chips back with the boxes.
    s.C.undo();
    assert.deepEqual(["poll", "giveaway"].map((n) => chipOn(s, n)), [true, false]);
});

test("SC3: a click with pixel jitter, a drag back to the start or an edit to the same value is no change", async () => {
    const s = setup();
    await containersMode(s);
    const a = () => s.C.state.model.slots[0];
    // 1px of jitter: no move, no undo step, still saved.
    fire(s.win, slotEl(s, "a"), "mousedown", { button: 0, clientX: 100, clientY: 100 });
    fire(s.win, s.doc, "mousemove", { clientX: 101, clientY: 100 });
    fire(s.win, s.doc, "mouseup", {});
    assert.equal(s.C.state.selectedId, "a");
    assert.equal(s.C.state.dirty, false);
    assert.equal(s.C.state.history.length, 0);
    assert.equal(s.$("mc-btn-undo").disabled, true);
    // Past the threshold but inside the snap grid: still no change.
    fire(s.win, slotEl(s, "a"), "mousedown", { button: 0, clientX: 100, clientY: 100 });
    fire(s.win, s.doc, "mousemove", { clientX: 102, clientY: 102 });
    fire(s.win, s.doc, "mouseup", {});
    assert.equal(s.C.state.history.length, 0);
    // A real drag moves on the grid (the canvas is drawn at 0.5).
    fire(s.win, slotEl(s, "a"), "mousedown", { button: 0, clientX: 100, clientY: 100 });
    fire(s.win, s.doc, "mousemove", { clientX: 100, clientY: 110 });
    fire(s.win, s.doc, "mouseup", {});
    assert.deepEqual([a().x, a().y], [0, 20]);
    assert.equal(s.C.state.history.length, 1);
    // Away and back again: the drag's undo step is taken back out, redo survives.
    s.C.undo();
    assert.equal(s.C.state.future.length, 1);
    fire(s.win, slotEl(s, "a"), "mousedown", { button: 0, clientX: 100, clientY: 100 });
    fire(s.win, s.doc, "mousemove", { clientX: 160, clientY: 100 });
    assert.equal(s.C.state.dirty, true, "unsaved while away");
    fire(s.win, s.doc, "mousemove", { clientX: 100, clientY: 100 });
    fire(s.win, s.doc, "mouseup", {});
    assert.equal(s.C.state.dirty, false);
    assert.equal(s.C.state.history.length, 0);
    assert.equal(s.C.state.future.length, 1, "redo kept");
    // A resize handle pressed with jitter.
    s.C.state.selectedId = "a";
    s.C.renderCanvas();
    fire(s.win, slotEl(s, "a").querySelector(".mc-handle--se"), "mousedown", { clientX: 0, clientY: 0 });
    fire(s.win, s.doc, "mousemove", { clientX: 1, clientY: 1 });
    fire(s.win, s.doc, "mouseup", {});
    assert.equal(s.C.state.dirty, false);
    // Typing X = 1000, then back to 0: back at "Saved"; typing the same value adds no step.
    const host = await selectSlot(s, "a");
    const x = rowInput(host, "X");
    x.value = "1000";
    fire(s.win, x, "change");
    assert.equal(s.C.state.dirty, true);
    x.value = "0";
    fire(s.win, x, "change");
    assert.equal(s.C.state.dirty, false);
    const steps = s.C.state.history.length;
    x.value = "0";
    fire(s.win, x, "change");
    assert.equal(s.C.state.history.length, steps, "no step for no change");
});

test("SC10: saving keeps undo and redo; undoing past the save shows Unsaved again", async () => {
    const s = setup();
    await containersMode(s);
    s.C.commit(() => { s.C.state.model.slots[0].x = 100; });
    s.C.commit(() => { s.C.state.model.slots[0].x = 200; });
    await s.C.saveCurrent();
    await settle();
    assert.equal(s.C.state.dirty, false);
    assert.equal(s.$("mc-btn-undo").disabled, false);
    s.C.undo();
    assert.equal(s.C.state.model.slots[0].x, 100);
    assert.equal(s.C.state.dirty, true);
    s.C.redo();
    assert.equal(s.C.state.dirty, false);
});

test("SC5: picking % for an empty limit keeps %, and the number typed next is saved as %", async () => {
    const link = (role) => ({ id: "S", axis: "vertical", role, when_empty: "collapse", min_px: 0, min_pct: 0, max_px: null, max_pct: null });
    const s = setup({ containers: { main: model({ slots: [slot("a", { link: link("locked") }), slot("b", { y: 400, link: link("flexible") })] }) } });
    await containersMode(s);
    await selectSlot(s, "b");
    const row = (label) => s.$("mc-inspector-host").querySelectorAll(".ss-form-row").find((r) => r.querySelector("label").textContent === label);
    let unit = row("Never bigger than").querySelector(".mc-unit");
    unit.value = "pct";
    fire(s.win, unit, "change");
    assert.equal(row("Never bigger than").querySelector(".mc-unit").value, "pct", "no snap back to px");
    assert.equal(s.C.state.dirty, false, "a unit with no number is no edit");
    const max = row("Never bigger than").querySelector("input");
    max.value = "50";
    fire(s.win, max, "change");
    const l = s.C.state.model.slots[1].link;
    assert.deepEqual([l.max_px, l.max_pct], [null, 50]);
    unit = row("Never smaller than").querySelector(".mc-unit");
    unit.value = "pct";
    fire(s.win, unit, "change");
    assert.equal(row("Never smaller than").querySelector(".mc-unit").value, "pct");
    const min = row("Never smaller than").querySelector("input");
    min.value = "20";
    fire(s.win, min, "change");
    assert.deepEqual([l.min_px, l.min_pct], [0, 20]);
});

test("SC7: boxes short or narrow on screen drop the edge handles that would cover their middle", async () => {
    const s = setup({ containers: { main: model({ slots: [slot("a", { w: 300, h: 55 }), slot("b", { x: 500, w: 40, h: 40 })] }) } });
    await containersMode(s);
    s.C.state.selectedId = "a";
    s.C.setZoom(1);
    assert.equal(slotEl(s, "a").classList.contains("is-short"), false);
    s.C.setZoom(0.25);
    assert.ok(slotEl(s, "a").classList.contains("is-short"), "55px at 25% is 14px on screen");
    assert.equal(slotEl(s, "a").classList.contains("is-narrow"), false);
    assert.ok(slotEl(s, "b").classList.contains("is-short") && slotEl(s, "b").classList.contains("is-narrow"));
});

test("SC8: crowded tags move inside their box first; a closed-up box's tag is never tucked; space labels count", async () => {
    const link = (role) => ({ id: "S", axis: "vertical", role, when_empty: "collapse", min_px: 0, min_pct: 0, max_px: null, max_pct: null });
    const s = setup({ containers: { main: model({ slots: [
        slot("a", { template: "dyn", y: 100, h: 100, z: 2, link: link("locked") }),
        slot("b", { template: "chat", y: 200, h: 300, z: 1, link: link("flexible") }),
    ] }) } });
    await containersMode(s);
    s.C.setZoom(1); // tags above the boxes (at the fake fit zoom every tag sits inside)
    const layer = () => s.doc.querySelector("#mc-canvas > .mc-tags");
    const label = () => s.doc.querySelector(".mc-space .mc-space__label");
    assert.equal(label().textContent, "S · top to bottom", "the space label is a real element now");
    const R = (left, top, width, height) => ({ left, top, width, height, right: left + width, bottom: top + height });
    const tag = (id) => tagEl(s, id);
    label()._rect = R(0, 500, 100, 16);
    slotEl(s, "a")._rect = R(0, 100, 400, 100); tag("a")._rect = R(0, 75, 80, 20);
    slotEl(s, "b")._rect = R(0, 200, 400, 300); tag("b")._rect = R(0, 175, 80, 20);
    // b's tag above b covers a (the box right above it); inside b it is clear.
    const outside = R(0, 175, 80, 20);
    tag("b").getBoundingClientRect = () => (tag("b").classList.contains("is-nudged") ? R(10, 210, 80, 20) : outside);
    s.C.declutterTags(layer());
    assert.deepEqual(["is-nudged", "is-compact", "is-tucked"].filter((c) => tag("b").classList.contains(c)), ["is-nudged"]);
    // A label in the way of the inside spot too: tucked, back at its usual spot.
    label()._rect = R(10, 210, 80, 20);
    s.C.declutterTags(layer());
    assert.ok(tag("b").classList.contains("is-tucked"));
    assert.equal(tag("b").classList.contains("is-nudged"), false);
    // A closed-up box keeps its tag (only the tag can pick it), even when it hits another one.
    s.C.state.simulate.a = "empty";
    s.C.renderCanvas();
    assert.ok(slotEl(s, "a").classList.contains("is-collapsed"));
    assert.equal(slotEl(s, "a").style.zIndex, "1000", "a closed-up box sits above the other boxes");
    slotEl(s, "a")._rect = R(0, 100, 400, 6); tag("a")._rect = R(0, 75, 80, 20);
    slotEl(s, "b")._rect = R(0, 100, 400, 400);
    tag("b").getBoundingClientRect = () => R(0, 75, 80, 20);
    s.C.declutterTags(layer());
    assert.equal(tag("a").classList.contains("is-tucked"), false);
    assert.ok(tag("b").classList.contains("is-tucked"), "the other tag makes room");
});

test("SC9/SC12: scene wording: web address fields, the fallback address, the lone Fills-leftover summary", async () => {
    const lone = { id: "S", axis: "vertical", role: "flexible", when_empty: "collapse", min_px: 0, min_pct: 0, max_px: null, max_pct: null };
    const s = setup({ containers: { main: model({ slots: [slot("a", { template: "chat", link: lone })] }) } });
    await containersMode(s);
    assert.equal(s.C.suggestRoute("!!!"), "scene");
    s.$("mc-btn-create").click();
    await settle();
    const labels = s.doc.querySelectorAll(".ss-create-overlay .ss-form-row > label").map((l) => l.textContent);
    assert.deepEqual(labels.slice(0, 2), ["Name", "Web address"]);
    assert.equal(s.doc.querySelector(".ss-create-overlay").textContent.includes("Route"), false);
    s.doc.querySelector(".ss-create-overlay .ss-modal__foot button").click();
    const host = await selectSlot(s, "a");
    assert.match(summary(host), /“chat” is the only box in this shared space/);
    assert.equal(host.querySelector('[data-mc-section="sizing"] .ss-collapse__sum').textContent, "Fills leftover · S");
});

test("SC16: inspector redraws keep the focus on the same control; library and bottom-bar keys never touch the box", async () => {
    const link = (role) => ({ id: "S", axis: "vertical", role, when_empty: "collapse", min_px: 0, min_pct: 0, max_px: null, max_pct: null });
    const s = setup({ containers: { main: model({ slots: [slot("a", { template: "alerts", link: link("locked") }), slot("b", { template: "chat", y: 400, link: link("flexible") })] }) } });
    await containersMode(s);
    await selectSlot(s, "a");
    for (const label of ["Fit", "Template", "When nothing shows", "Boxes stack"]) {
        const el = rowInput(s.$("mc-inspector-host"), label);
        el.focus();
        fire(s.win, el, "change");
        const active = s.doc.activeElement;
        assert.notEqual(active, s.doc.body, label + ": focus kept");
        assert.equal(active.closest(".ss-form-row").querySelector("label").textContent, label);
    }
    // Arrow keys and Backspace on a library card or the bottom bar leave the selected box alone.
    const card = s.doc.querySelector("#mc-template-list .mc-template");
    card.focus();
    fire(s.win, card, "keydown", { key: "ArrowDown" });
    fire(s.win, card, "keydown", { key: "Backspace" });
    assert.equal(s.C.state.model.slots.length, 2);
    assert.equal(s.C.state.model.slots[0].y, 0);
    fire(s.win, s.$("mc-btn-placeholders"), "keydown", { key: "ArrowRight" });
    assert.equal(s.C.state.model.slots[0].x, 0);
    // The pretend segments: one tab stop, arrows pick the next option.
    const segs = () => s.$("mc-simulate-seg").querySelectorAll("[data-sim]");
    assert.deepEqual(segs().map((b) => b.tabIndex), [0, -1, -1, -1]);
    segs()[0].focus();
    fire(s.win, segs()[0], "keydown", { key: "ArrowRight" });
    assert.deepEqual(plain(s.C.state.simulate), { a: "empty" });
    assert.equal(s.doc.activeElement.getAttribute("data-sim"), "empty");
    assert.deepEqual(segs().map((b) => b.tabIndex), [-1, 0, -1, -1]);
    fire(s.win, segs()[1], "keydown", { key: "ArrowLeft" });
    assert.deepEqual(plain(s.C.state.simulate), {});
    // Remove from scene: the focus goes to the canvas, not the page.
    const host = await selectSlot(s, "b");
    const remove = host.querySelectorAll("button").find((b) => /Remove from scene/.test(b.textContent));
    remove.focus();
    remove.click();
    assert.equal(s.doc.activeElement.id, "mc-canvas");
    // Closing a dialog opened from the ⋯ menu (the menu item is gone) gives the focus to ⋯.
    const d = setup();
    await containersMode(d);
    d.doc.body.focus();
    d.$("mc-btn-create").click();
    await settle();
    d.doc.querySelector(".ss-create-overlay .ss-modal__foot button").click();
    assert.equal(d.doc.activeElement.id, "ss-btn-more");
});

test("A14: every Scenes inspector field is named by its row's label; the scene canvas has a name", async () => {
    const s = setup({ containers: { main: model({ slots: [slot("a", { template: "poll" })] }) } });
    await containersMode(s);
    const named = (host) => host.querySelectorAll(".ss-form-row").map((row) => {
        const f = row.querySelector("input:not([type=hidden]), select, textarea");
        if (!f) { return null; }
        if (f.getAttribute("aria-label") || f.getAttribute("aria-labelledby")) { return true; }
        const label = row.querySelector("label");
        return !!(label && f.id && label.htmlFor === f.id && label.textContent.trim());
    }).filter((x) => x !== null);
    let host = s.$("mc-inspector-host");
    s.C.state.selectedId = null;
    s.C.renderAll();
    host = s.$("mc-inspector-host");
    host.querySelectorAll("details").forEach((d) => d.setAttribute("open", ""));
    s.C.renderAll();
    const scene = named(s.$("mc-inspector-host"));
    assert.ok(scene.length >= 3, "scene fields found");
    assert.ok(scene.every(Boolean), "scene settings: every field has a name");
    host = await selectSlot(s, "a");
    const box = named(host);
    assert.ok(box.length >= 3, "box fields found");
    assert.ok(box.every(Boolean), "box settings: every field has a name");
    assert.equal(rowInput(host, "Template").id, host.querySelectorAll(".ss-form-row")
        .find((r) => r.querySelector("label").textContent === "Template").querySelector("label").htmlFor);
    assert.ok(s.$("mc-canvas").getAttribute("aria-label"), "the scene canvas is named");
});

test("VN2/VN5: switching a limit's unit keeps the same limit (px <-> % of the space); unknown size keeps it and says why", async () => {
    const link = (role, over = {}) => Object.assign({ id: "S", axis: "vertical", role, when_empty: "collapse", min_px: 0, min_pct: 0, max_px: null, max_pct: null }, over);
    // The space runs from y 0 to 700 (a: 0..300, b: 400..700).
    const s = setup({ containers: { main: model({ slots: [slot("a", { link: link("locked") }), slot("b", { y: 400, link: link("flexible", { min_px: 140, max_px: 350 }) })] }) } });
    await containersMode(s);
    await selectSlot(s, "b");
    const row = (label) => s.$("mc-inspector-host").querySelectorAll(".ss-form-row").find((r) => r.querySelector("label").textContent === label);
    assert.equal(row("Never smaller than").querySelector(".mc-unit").getAttribute("aria-label"), "Never smaller than, unit");
    assert.equal(row("Never bigger than").querySelector(".mc-unit").getAttribute("aria-label"), "Never bigger than, unit");
    const pick = (label, value) => {
        const unit = row(label).querySelector(".mc-unit");
        unit.value = value;
        fire(s.win, unit, "change");
    };
    const l = () => s.C.state.model.slots[1].link;
    pick("Never smaller than", "pct");
    pick("Never bigger than", "pct");
    assert.deepEqual([l().min_px, l().min_pct, l().max_px, l().max_pct], [0, 20, null, 50], "140 of 700 is 20 %, 350 is 50 %");
    assert.equal(row("Never smaller than").querySelector("input").value, "20");
    // Straight back: the pixels it had, not a rounded-off number.
    pick("Never smaller than", "px");
    pick("Never bigger than", "px");
    assert.deepEqual([l().min_px, l().min_pct, l().max_px, l().max_pct], [140, 0, 350, null]);
    // A % limit switched to px is that share of the space.
    pick("Never smaller than", "pct");
    const min = row("Never smaller than").querySelector("input");
    min.value = "10";
    fire(s.win, min, "change");
    pick("Never smaller than", "px");
    assert.deepEqual([l().min_px, l().min_pct], [70, 0]);
    // No size to go by: the limit stays, the unit list goes back, and a note says why.
    const Layout = s.win.MycelianContainerLayout;
    const real = Layout.groupExtent;
    Layout.groupExtent = () => [0, 0];
    try {
        pick("Never bigger than", "pct");
    } finally {
        Layout.groupExtent = real;
    }
    assert.deepEqual([l().max_px, l().max_pct], [350, null]);
    assert.equal(row("Never bigger than").querySelector(".mc-unit").value, "px");
    assert.equal(s.notes.at(-1).title, "Couldn't switch the unit");
    assert.match(s.notes.at(-1).message, /no size yet/);
});

test("VN3/VN4: thin or tiny boxes keep their middle free of handles; a resize never touches the axis the pointer didn't move", async () => {
    const s = setup({ containers: { main: model({ slots: [slot("thin", { x: 700, y: 500, w: 400, h: 10 }), slot("tiny", { x: 100, y: 100, w: 40, h: 20 })] }) } });
    await containersMode(s);
    s.C.state.selectedId = "thin";
    s.C.setZoom(0.5);
    const cls = (id) => ["is-short", "is-narrow", "is-flat", "is-slim"].filter((c) => slotEl(s, id).classList.contains(c));
    assert.deepEqual(cls("thin"), ["is-short", "is-flat"], "5px tall on screen: a line, so only the side handles");
    assert.deepEqual(cls("tiny"), ["is-short", "is-narrow", "is-flat"], "tiny both ways: one corner, outside the box");
    s.C.setZoom(2);
    assert.deepEqual(cls("thin"), ["is-short"], "20px tall on screen: corners and sides");
    // Dragging the top-right corner sideways only widens a 10px box: no jump to 20px, no move up.
    const thin = () => s.C.state.model.slots.find((x) => x.id === "thin");
    const drag = (dir, dx, dy) => {
        fire(s.win, slotEl(s, "thin").querySelector(".mc-handle--" + dir), "mousedown", { clientX: 0, clientY: 0 });
        fire(s.win, s.doc, "mousemove", { clientX: dx, clientY: dy });
        fire(s.win, s.doc, "mouseup", {});
        const t = thin();
        return [t.x, t.y, t.w, t.h];
    };
    s.C.setZoom(1); // the fake canvas is drawn at half size: 1 screen px = 2 scene px
    assert.deepEqual(drag("ne", 20, 0), [700, 500, 440, 10]);
    assert.deepEqual(drag("e", 20, 1), [700, 500, 480, 10], "a pixel of wobble is not a height change");
    assert.deepEqual(drag("se", 10, 30), [700, 500, 500, 70], "the corner follows the pointer both ways");
    s.C.undo();
    assert.deepEqual([thin().y, thin().h], [500, 10]);
    assert.deepEqual(drag("n", 0, 15), [700, 500, 480, 10], "a box under 20px isn't pushed up to 20px");
    assert.deepEqual(drag("n", 0, -15), [700, 470, 480, 40]);
});

test("VN8: an Undo or Redo that turns its own button off hands the focus to the other one, else the canvas", async () => {
    const s = setup();
    await containersMode(s);
    s.C.commit(() => { s.C.state.model.name = "Y"; });
    const undo = s.$("mc-btn-undo");
    const redo = s.$("mc-btn-redo");
    undo.focus();
    undo.click();
    assert.equal(undo.disabled, true);
    assert.equal(s.doc.activeElement, redo, "the last Undo: focus on Redo");
    redo.click();
    assert.equal(redo.disabled, true);
    assert.equal(s.doc.activeElement, undo, "the last Redo: focus on Undo");
    s.C.state.history = [];
    s.C.state.future = [];
    s.C.updateToolbar();
    assert.equal(s.doc.activeElement, s.$("mc-canvas"), "both off: the canvas");
});

test("VN1: a tag crowded inside its box by a closed-up box's tag moves a line down; the selected tag makes way too", async () => {
    const link = (role) => ({ id: "S", axis: "vertical", role, when_empty: "collapse", min_px: 0, min_pct: 0, max_px: null, max_pct: null });
    const s = setup({ containers: { main: model({ slots: [
        slot("a", { template: "dyn", y: 0, h: 100, z: 2, link: link("locked") }),
        slot("b", { template: "chat", y: 120, h: 300, z: 1, link: link("flexible") }),
    ] }) } });
    await containersMode(s);
    s.C.state.simulate.a = "empty";
    s.C.renderCanvas();
    assert.ok(slotEl(s, "a").classList.contains("is-collapsed"));
    const layer = () => s.doc.querySelector("#mc-canvas > .mc-tags");
    const R = (left, top, width, height) => ({ left, top, width, height, right: left + width, bottom: top + height });
    const tag = (id) => tagEl(s, id);
    const place = (bHeight) => {
        s.doc.querySelectorAll(".mc-space__label").forEach((l) => { l._rect = R(0, 900, 10, 10); });
        slotEl(s, "a")._rect = R(0, 0, 400, 1);
        slotEl(s, "b")._rect = R(0, 0, 400, bHeight);
        tag("a")._rect = R(4, 4, 160, 20);
        // Both tags sit inside at the top; b's, one line down, is clear of a's.
        tag("b").getBoundingClientRect = () => (tag("b").classList.contains("is-stacked") ? R(4, 28, 120, 20) : R(4, 4, 120, 20));
    };
    place(300);
    s.C.declutterTags(layer());
    assert.ok(tag("b").classList.contains("is-stacked"), "moved a line down");
    assert.equal(tag("b").classList.contains("is-tucked"), false, "still names its box");
    assert.equal(tag("a").classList.contains("is-tucked"), false);
    // Selected, it makes way for the closed-up box's tag the same way (and is never tucked).
    s.C.state.selectedId = "b";
    s.C.renderCanvas();
    place(300);
    s.C.declutterTags(layer());
    assert.ok(tag("b").classList.contains("is-stacked"));
    // No room lower down in a short box: the selected tag stays where it was, shown.
    place(30);
    s.C.declutterTags(layer());
    assert.deepEqual(["is-stacked", "is-tucked", "is-compact"].filter((c) => tag("b").classList.contains(c)), []);
});

/* ------------------------------------------------------------------ stacking, nudging, sizes, half-typed fields */

const paintOrder = (s) => s.doc.querySelectorAll("#mc-canvas .mc-slot").map((n, i) => ({ id: n.dataset.slot, z: Number(n.style.zIndex), i }))
    .sort((a, b) => a.z - b.z || a.i - b.i).map((n) => n.id).join("");
const stackScene = (...zs) => setup({ containers: { main: model({ slots: zs.map((z, i) => slot("abcd"[i], { z })) }) } });
async function stackStep(s, id, label) {
    await selectSlot(s, id);
    s.$("mc-inspector-host").querySelectorAll("button").find((b) => b.textContent === label).click();
    return paintOrder(s);
}

test("Bring forward and Send backward pass the next box on the first click", async () => {
    const s = stackScene(1, 2, 3);
    await containersMode(s);
    assert.equal(await stackStep(s, "a", "Bring forward"), "bac");
    assert.equal(await stackStep(s, "a", "Bring forward"), "bca");
    const steps = s.C.state.history.length;
    assert.equal(await stackStep(s, "a", "Bring forward"), "bca", "already on top");
    assert.equal(s.C.state.history.length, steps, "nothing to undo then");
    assert.equal(await stackStep(s, "c", "Send backward"), "cba");
    s.C.undo();
    assert.equal(paintOrder(s), "bca");
});

test("stacking works with equal numbers, 0 and the highest number", async () => {
    let s = stackScene(1, 1, 1);
    await containersMode(s);
    assert.equal(await stackStep(s, "a", "Bring forward"), "bac");
    assert.equal(await stackStep(s, "c", "Send backward"), "bca");
    s = stackScene(0, 1);
    await containersMode(s);
    assert.equal(await stackStep(s, "b", "Send backward"), "ba");
    s = stackScene(999, 999);
    await containersMode(s);
    assert.equal(await stackStep(s, "a", "Bring forward"), "ba");
    assert.ok(s.C.state.model.slots.every((x) => x.z >= 0 && x.z <= 999));
});

test("an arrow key right after Undo is an undo step of its own", async () => {
    const s = setup();
    await containersMode(s);
    await selectSlot(s, "b");
    const key = (k, init = {}) => fire(s.win, s.$("mc-canvas"), "keydown", Object.assign({ key: k }, init));
    key("ArrowRight");
    s.clock.tick(200);
    key("z", { ctrlKey: true });
    key("ArrowRight");
    assert.equal(s.C.slotById("b").x, 501);
    assert.deepEqual([s.C.state.history.length, s.C.state.future.length], [1, 0]);
    key("z", { ctrlKey: true });
    assert.equal(s.C.slotById("b").x, 500);
});

test("a template saved with a new size gives new boxes that size; unsaved sizes don't count", async () => {
    const models = { poll: { template_name: "poll", design: { width: 300, height: 100 } }, giveaway: { template_name: "giveaway", design: { width: 500, height: 200 } } };
    const s = setup({ models });
    let open = models.giveaway;
    let dirty = false;
    s.win.SporeStudioEditor = { model: () => open, dirty: () => dirty };
    await containersMode(s);
    await settle(30);
    s.$("ss-mode-templates").click();
    s.win.MycelianContainerEditor.templateSaved({ template_name: "poll", design: { width: 900, height: 500 } });
    open = { template_name: "giveaway", design: { width: 50, height: 60 } };
    dirty = true;
    await containersMode(s);
    await settle(30);
    assert.deepEqual(plain(s.C.newBoxSize("poll")), { w: 900, h: 500 });
    assert.deepEqual(plain(s.C.newBoxSize("giveaway")), { w: 500, h: 200 });
});

test("a press on empty canvas, and a redraw, save a value still being typed in the inspector", async () => {
    const s = setup();
    await containersMode(s);
    // Like WebKit (the Mac app): change fires when the field loses focus, not when it is removed.
    const typeW = async (value) => {
        const host = await selectSlot(s, "a");
        const w = host.querySelectorAll(".ss-form-row").find((r) => r.querySelector("label") && r.querySelector("label").textContent.trim() === "W").querySelector("input");
        let typed = true;
        w.addEventListener("blur", () => { if (typed) { typed = false; w.dispatchEvent(new s.win.Event("change", { bubbles: true })); } });
        w.focus();
        w.value = value;
    };
    await typeW("555");
    fire(s.win, s.$("mc-canvas"), "mousedown", { button: 0, clientX: 900, clientY: 500 });
    assert.equal(s.C.state.selectedId, null);
    assert.equal(s.C.slotById("a").w, 555);
    await typeW("444");
    s.C.renderAll();
    assert.equal(s.C.slotById("a").w, 444);
});

/* ------------------------------------------------------------------ bug hunt: SCENES-1 … SCENES-22 */

const emit = (s, type, detail) => s.doc.dispatchEvent(new s.win.CustomEvent(type, { detail }));
const posts = (s, end) => s.fetch.calls.filter((c) => c.url.endsWith(end)).map((c) => JSON.parse(c.body));
const ids = (s) => s.doc.querySelectorAll("#mc-canvas .mc-slot").map((el) => el.dataset.slot);
const key = (s, k, init = {}) => fire(s.win, s.$("mc-canvas"), "keydown", Object.assign({ key: k }, init));
const button = (host, text) => host.querySelectorAll("button").find((b) => b.textContent.trim() === text);

test("SCENES-1: leaving Scenes empties the canvas, so no template page keeps running; coming back draws it again", async () => {
    const s = setup();
    await containersMode(s);
    const frames = s.doc.querySelectorAll("#mc-canvas iframe");
    assert.equal(frames.length, 2);
    let stopped = 0;
    frames.forEach((f) => { f._mcWatch = { stop: () => { stopped += 1; } }; });
    s.$("ss-mode-templates").click();
    await settle();
    assert.equal(s.doc.querySelectorAll("#mc-canvas iframe").length, 0);
    assert.equal(stopped, 2);
    s.C.renderAll();
    assert.equal(s.doc.querySelectorAll("#mc-canvas iframe").length, 0, "nothing draws it while it is out of sight");
    await containersMode(s);
    assert.equal(s.doc.querySelectorAll("#mc-canvas iframe").length, 2);
});

test("SCENES-4: a renamed template is followed in the open scene, its unsaved changes and its undo steps", async () => {
    const s = setup({ templates: { spore: ["poll"], builtin: ["alerts_2"], legacy: ["chat"] } });
    await containersMode(s);
    s.C.commit(() => { s.C.slotById("a").x = 40; });
    emit(s, "spore-studio:template-renamed", { old: "alerts", new: "alerts_2" });
    await settle();
    assert.equal(s.C.slotById("a").template, "alerts_2");
    assert.ok(!slotEl(s, "a").classList.contains("is-missing"));
    s.C.undo();
    assert.deepEqual([s.C.slotById("a").template, s.C.slotById("a").x], ["alerts_2", 0]);
    assert.equal(s.C.state.dirty, false, "only the rename: the server saved that itself");
    emit(s, "spore-studio:template-renamed", {});
    assert.equal(s.C.slotById("a").template, "alerts_2");
});

test("SCENES-4: a deleted template shows as missing at once", async () => {
    const s = setup();
    await containersMode(s);
    s.fetch.on("/api/spore-studio/container-templates", { spore: [], builtin: ["alerts"], legacy: [] });
    emit(s, "spore-studio:template-deleted", { name: "chat" });
    await settle();
    assert.ok(slotEl(s, "b").classList.contains("is-missing"));
});

test("SCENES-4: coming back to Scenes shows the saved scene as it is now; a deleted one makes room for the next", async () => {
    const s = setup();
    await containersMode(s);
    s.$("ss-mode-templates").click();
    await settle();
    s.data.containers.main.slots[0].template = "poll";
    await containersMode(s);
    assert.equal(s.C.slotById("a").template, "poll");
    s.$("ss-mode-templates").click();
    await settle();
    delete s.data.containers.main;
    await containersMode(s);
    assert.equal(s.C.state.savedRoute, "side");
});

test("SCENES-4: a scene that changed on disk is only replaced after asking", async () => {
    const s = setup();
    await containersMode(s);
    s.C.commit(() => { s.C.state.model.name = "Mine"; });
    const changed = { status: 409, body: { error: "This scene changed since you opened it.", changed: true } };
    s.fetch.on("/api/spore-studio/containers/save", (u, init) => (JSON.parse(init.body).force ? { container: JSON.parse(init.body).container } : changed));
    let p = s.C.saveCurrent();
    await confirmDialog(s, false);
    assert.equal(await p, false);
    assert.equal(s.C.state.dirty, true, "Keep editing keeps the changes");
    assert.equal(posts(s, "/containers/save")[0].base.name, "Main", "the server gets what this editor loaded");
    p = s.C.saveCurrent();
    await confirmDialog(s, true);
    assert.equal(await p, true);
    assert.equal(posts(s, "/containers/save").at(-1).force, true);
    assert.equal(s.C.state.dirty, false);
});

test("SCENES-5: a box on a full-screen background pairs with the box next to it, not with the background", async () => {
    const m = model({ slots: [
        slot("bg", { template: "poll", w: 1920, h: 1080, z: 0 }),
        slot("a", { template: "alerts", x: 100, y: 100, h: 200 }),
        slot("b", { template: "chat", x: 100, y: 310, h: 200 }),
    ] });
    const s = setup({ containers: { main: m } });
    await containersMode(s);
    assert.equal(s.C.stackNeighbour(s.C.slotById("a")).other.id, "b");
});

test("SCENES-6: the warning bar stays as it is while a box is dragged (it would move the canvas)", async () => {
    const s = setup();
    await containersMode(s);
    fire(s.win, slotEl(s, "a"), "mousedown", { button: 0, clientX: 0, clientY: 0 });
    fire(s.win, s.doc, "mousemove", { clientX: -500, clientY: 0 });
    assert.ok(s.C.slotById("a").x <= -400);
    assert.equal(s.$("mc-warnings").hidden, true);
    fire(s.win, s.doc, "mouseup", {});
    assert.equal(s.$("mc-warnings").hidden, false);
    assert.match(s.$("mc-warnings").textContent, /“alerts” is outside the scene/);
});

test("SCENES-8: Scale from design size starts at the template's own size and follows a template swap", async () => {
    const s = setup({ models: { alerts: { design: { width: 800, height: 600 } }, poll: { design: { width: 460, height: 480 } } } });
    await containersMode(s);
    await settle(30);
    let host = await selectSlot(s, "a");
    const pick = (label, value) => {
        const row = host.querySelectorAll(".ss-form-row").find((r) => r.querySelector("label") && r.querySelector("label").textContent === label);
        const sel = row.querySelector("select");
        sel.value = value;
        fire(s.win, sel, "change");
        host = s.$("mc-inspector-host");
    };
    pick("Fit", "scale");
    const a = () => s.C.slotById("a");
    assert.deepEqual([a().design_width, a().design_height], [800, 600]);
    pick("Template", "poll");
    assert.deepEqual([a().design_width, a().design_height], [460, 480]);
    a().design_width = 500;
    pick("Template", "alerts");
    assert.equal(a().design_width, 500, "a size someone typed stays");
});

test("SCENES-10: a double click on Save saves once; changes made meanwhile are saved right after", async () => {
    const s = setup();
    await containersMode(s);
    s.C.commit(() => { s.C.state.model.name = "A"; });
    s.$("mc-btn-save").click();
    s.$("mc-btn-save").click();
    await settle();
    assert.equal(posts(s, "/containers/save").length, 1);
    s.C.commit(() => { s.C.state.model.name = "B"; });
    const first = s.C.saveCurrent();
    s.C.commit(() => { s.C.state.model.name = "C"; });
    s.C.saveCurrent();
    await first;
    await settle();
    assert.deepEqual(posts(s, "/containers/save").map((b) => b.container.name), ["A", "B", "C"]);
    assert.equal(s.C.state.dirty, false);
});

test("SCENES-10: a save that finishes after another scene opened leaves that scene alone", async () => {
    const s = setup();
    await containersMode(s);
    s.C.commit(() => { s.C.state.model.name = "A"; });
    let answer;
    s.fetch.on("/api/spore-studio/containers/save", (u, init) => new Promise((r) => { answer = () => r({ container: JSON.parse(init.body).container }); }));
    const p = s.C.saveCurrent();
    await settle();
    await s.C.loadContainer("side");
    answer();
    await p;
    await settle();
    assert.deepEqual([s.C.state.model.route, s.C.state.savedRoute], ["side", "side"]);
});

test("SCENES-10: of two scenes asked for quickly, the last one opens", async () => {
    const s = setup();
    await containersMode(s);
    let slow;
    s.fetch.on("/api/spore-studio/containers/main", () => new Promise((r) => { slow = () => r(model()); }));
    const one = s.C.loadContainer("main");
    await s.C.loadContainer("side");
    slow();
    await one;
    assert.equal(s.C.state.savedRoute, "side");
});

test("SCENES-11: keys do nothing to the scene while All templates covers it", async () => {
    const s = setup();
    await containersMode(s);
    await selectSlot(s, "b");
    let home = true;
    s.win.SporeStudioShell = { homeVisible: () => home };
    key(s, "Delete");
    key(s, "ArrowRight");
    assert.equal(s.C.slotById("b").x, 500);
    home = false;
    key(s, "ArrowRight");
    assert.equal(s.C.slotById("b").x, 501);
});

test("SCENES-12: dragging the gap bar shows the boxes share the space and how wide the gap is", async () => {
    const link = (role) => ({ id: "L", axis: "vertical", role, when_empty: "collapse", min_px: 0, min_pct: 0, max_px: null, max_pct: null });
    const s = setup({ containers: { main: model({ slots: [slot("a", { link: link("flexible") }), slot("b", { y: 300, link: link("flexible") })] }) } });
    await containersMode(s);
    fire(s.win, s.doc.querySelector(".mc-gutter--v"), "mousedown", { clientX: 0, clientY: 0 });
    fire(s.win, s.doc, "mousemove", { clientX: 0, clientY: 30 });
    const bar = s.doc.querySelector(".mc-gutter.is-dragging");
    assert.equal(bar.querySelector(".mc-gutter__size").textContent, "60 px");
    const top = parseFloat(slotEl(s, "b").style.top);
    const bottom = parseFloat(slotEl(s, "a").style.top) + parseFloat(slotEl(s, "a").style.height);
    assert.equal(top - bottom, 60, "the boxes give way while dragging, as they will live");
    fire(s.win, s.doc, "mouseup", {});
    assert.equal(s.doc.querySelector(".mc-gutter.is-dragging"), null);
    assert.equal(s.C.state.history.length, 1);
});

test("SCENES-14: a built-in or legacy template's box starts at the size that template has", async () => {
    const s = setup({ models: { chat: { legacy: true, design: { width: 420, height: 700 } } } });
    await containersMode(s);
    await settle(30);
    assert.deepEqual(plain(s.C.newBoxSize("chat")), { w: 420, h: 700 });
});

test("SCENES-20: boxes with the same Z-order are drawn in the scene's order, also after a template comes back", async () => {
    const s = setup({ containers: { main: model({ slots: [slot("a"), slot("b"), slot("c")] }) } });
    await containersMode(s);
    assert.deepEqual(ids(s), ["a", "b", "c"]);
    const all = s.C.state.model.slots;
    s.C.state.model.slots = [all[0], all[2]];
    s.C.renderCanvas();
    s.C.state.model.slots = all;
    s.C.renderCanvas();
    assert.deepEqual(ids(s), ["a", "b", "c"]);
    // A new box is in front even when the highest number is taken.
    s.C.slotById("b").z = 999;
    s.win.MycelianContainerEditor.addTemplate("poll");
    const slots = s.C.state.model.slots;
    assert.ok(slots.at(-1).z <= 999 && slots.slice(0, -1).every((o) => o.z < slots.at(-1).z));
    assert.ok(s.C.slotById("a").z < s.C.slotById("c").z && s.C.slotById("c").z < s.C.slotById("b").z, "the others keep their order");
});

test("SCENES-22: Delete asks about, and deletes, the saved scene while its new address isn't saved yet", async () => {
    const s = setup();
    await containersMode(s);
    s.C.commit(() => { s.C.state.model.route = "side"; });
    s.$("mc-btn-delete").click();
    await settle();
    assert.match(s.doc.querySelector(".ss-create-overlay").textContent, /Delete scene \/main\?/);
    await confirmDialog(s, true);
    assert.deepEqual(posts(s, "/containers/delete"), [{ route: "main" }]);
});

/* ------------------------------------------------------------------ gaps: SCENES-GAP-1 … SCENES-GAP-7 */

test("SCENES-GAP-1: Add to OBS opens the dialog for this scene, saves first, and uses the saved address", async () => {
    const s = setup();
    await containersMode(s);
    s.fetch.on("/api/spore-studio/obs-link", (u, init) => (init && init.method === "POST" ? { ok: true }
        : { connected: true, scenes: ["Live"], current: "Live", in_scenes: [], url: "http://127.0.0.1:5000/main", width: 1920, height: 1080 }));
    s.C.commit(() => { s.C.state.model.spacing = 12; });
    s.doc.querySelector("#mc-inspector-host .mc-obs-add").click();
    await settle();
    const add = s.doc.querySelector("[data-obs=add]");
    assert.equal(add.textContent, "Save and add");
    add.click();
    await settle();
    assert.equal(s.C.state.dirty, false);
    assert.deepEqual(posts(s, "/obs-link"), [{ name: "main", scene: "Live" }]);
});

test("SCENES-GAP-2: after an address change, the browser sources in OBS follow when you say so", async () => {
    const s = setup();
    await containersMode(s);
    s.fetch.on("/api/spore-studio/obs-link", { connected: true, sources: ["Overlay"] });
    s.C.commit(() => { s.C.state.model.route = "live"; });
    await s.C.saveCurrent();
    await settle();
    assert.match(s.doc.querySelector(".ss-create-overlay").textContent, /“Overlay” still opens the old address \/main/);
    await confirmDialog(s, true);
    assert.deepEqual(posts(s, "/obs-link").map((b) => [b.op, b.from, b.name, b.apply]), [["move", "main", "live", false], ["move", "main", "live", true]]);
    assert.equal(s.notes.at(-1).title, "OBS opens /live now");
    // Nothing in OBS opens it: no question. Not connected: say what to change.
    s.fetch.on("/api/spore-studio/obs-link", { connected: true, sources: [] });
    s.C.commit(() => { s.C.state.model.route = "live_2"; });
    await s.C.saveCurrent();
    await settle();
    assert.equal(s.doc.querySelector(".ss-create-overlay"), null);
    assert.equal(s.notes.at(-1).title, "Saved scene “/live_2”");
    s.fetch.on("/api/spore-studio/obs-link", { connected: false, sources: [] });
    s.C.commit(() => { s.C.state.model.route = "live_3"; });
    await s.C.saveCurrent();
    await settle();
    assert.match(s.notes.at(-1).message, /change the address to http:\/\/127\.0\.0\.1:5000\/live_3/);
});

test("SCENES-GAP-3: duplicate, copy and paste a box, also into another scene; each is one undo step", async () => {
    const link = { id: "L", axis: "vertical", role: "flexible", when_empty: "collapse", min_px: 0, min_pct: 0, max_px: null, max_pct: null };
    const s = setup({ containers: { main: model({ slots: [slot("a", { template: "alerts", opacity: 60, link })] }), side: model({ route: "side", slots: [] }) } });
    await containersMode(s);
    await selectSlot(s, "a");
    const d = key(s, "d", { ctrlKey: true });
    assert.equal(d.defaultPrevented, true);
    const copy = s.C.state.model.slots.at(-1);
    assert.deepEqual([copy.template, copy.opacity, copy.x, copy.y, copy.link, copy.z], ["alerts", 60, 20, 20, null, 2]);
    assert.notEqual(copy.id, "a");
    assert.equal(s.C.state.selectedId, copy.id);
    s.C.undo();
    assert.equal(s.C.state.model.slots.length, 1);
    await selectSlot(s, "a");
    key(s, "c", { ctrlKey: true });
    key(s, "v", { ctrlKey: true });
    key(s, "v", { ctrlKey: true });
    assert.deepEqual(plain(s.C.state.model.slots.map((o) => o.x)), [0, 20, 40], "pastes don't land on each other");
    s.C.discardContainerEdits();
    await s.C.loadContainer("side");
    key(s, "v", { ctrlKey: true });
    assert.equal(s.C.state.model.slots.length, 1);
    button(s.$("mc-inspector-host"), "Duplicate box").click();
    assert.equal(s.C.state.model.slots.length, 2);
});

test("SCENES-GAP-3: right-click on a box opens its menu", async () => {
    const s = setup();
    await containersMode(s);
    let menu = null;
    s.win.SporeStudioShell = { homeVisible: () => false, menu: (at, items, opts) => { menu = { at, items: items.filter((i) => i && i.label), label: opts.label }; } };
    const ev = fire(s.win, slotEl(s, "b"), "contextmenu", { clientX: 50, clientY: 60 });
    assert.equal(ev.defaultPrevented, true);
    assert.equal(s.C.state.selectedId, "b");
    assert.equal(menu.label, "Box “chat”");
    assert.deepEqual(plain(menu.items.map((i) => i.label)), ["Duplicate", "Copy", "Paste", "Bring forward", "Send backward", "Lock position", "Hide", "Remove from scene"]);
    const run = (label) => menu.items.find((i) => i.label === label).onSelect();
    run("Hide");
    assert.equal(s.C.slotById("b").visible, false);
    run("Lock position");
    assert.equal(s.C.slotById("b").locked_position, true);
    run("Remove from scene");
    assert.equal(s.C.state.model.slots.length, 1);
    s.C.undo();
    assert.equal(s.C.state.model.slots.length, 2);
});

test("SCENES-GAP-4: a dragged box lines up with the others and the scene's middle; Alt moves it freely", async () => {
    const s = setup({ containers: { main: model({ slots: [slot("a", { w: 403, h: 307 }), slot("b", { x: 900, y: 457, w: 200, h: 100 })] }) } });
    await containersMode(s);
    // Canvas at 0.5: 226 screen pixels down is 452; the top of b is at 457.
    fire(s.win, slotEl(s, "a"), "mousedown", { button: 0, clientX: 0, clientY: 0 });
    fire(s.win, s.doc, "mousemove", { clientX: 52, clientY: 226 });
    assert.deepEqual([s.C.slotById("a").x, s.C.slotById("a").y], [100, 457]);
    assert.ok(s.doc.querySelector("#mc-canvas .ss-guides, #mc-canvas [class*=guide]"), "a line shows what it lines up with");
    fire(s.win, s.doc, "mousemove", { clientX: 52, clientY: 226, altKey: true });
    assert.deepEqual([s.C.slotById("a").x, s.C.slotById("a").y], [104, 452]);
    fire(s.win, s.doc, "mouseup", {});
    assert.equal(s.doc.querySelector("#mc-canvas [class*=guide]"), null);
});

test("SCENES-GAP-4: Fill scene and Center", async () => {
    const s = setup();
    await containersMode(s);
    const host = await selectSlot(s, "b");
    button(host, "Center").click();
    const b = () => s.C.slotById("b");
    assert.deepEqual([b().x, b().y], [760, 390]);
    button(s.$("mc-inspector-host"), "Fill scene").click();
    assert.deepEqual([b().x, b().y, b().w, b().h], [0, 0, 1920, 1080]);
});

test("SCENES-GAP-5: a box has its own name, shown on its tag, in the list and in warnings", async () => {
    const s = setup({ containers: { main: model({ slots: [slot("a", { template: "alerts" }), slot("b", { template: "alerts", x: 3000, name: "" })] }) } });
    await containersMode(s);
    const host = await selectSlot(s, "b");
    const name = rowInput(host, "Box name");
    assert.equal(name.placeholder, "alerts");
    name.value = "  Big   <b>alert</b> ";
    fire(s.win, name, "change");
    assert.equal(s.C.slotById("b").name, "Big <b>alert</b>");
    assert.equal(host.querySelector(".mc-head .ss-elhead__id").textContent, "Big <b>alert</b>");
    assert.equal(tagEl(s, "b").querySelector(".mc-slot__label").textContent, "Big <b>alert</b>");
    assert.match(s.$("mc-warnings").textContent, /“Big <b>alert<\/b>” is outside the scene/);
    button(s.$("mc-warnings"), "Bring it back").click();
    assert.equal(s.C.slotById("b").x, 1520);
    assert.equal(s.$("mc-warnings").hidden, true);
});

test("SCENES-GAP-5: the Boxes list picks, hides, locks and reorders, front first, and keeps the keyboard", async () => {
    const s = setup();
    await containersMode(s);
    const rows = () => s.doc.querySelectorAll("#mc-inspector-host .mc-boxes__row");
    const names = () => rows().map((r) => r.querySelector(".mc-boxes__name").textContent);
    const btn = (row, label) => rows()[row].querySelectorAll("button").find((b) => b.getAttribute("aria-label").startsWith(label));
    assert.deepEqual(names(), ["chat", "alerts"], "same number: the later one is in front");
    const hide = btn(0, "Hide");
    hide.focus();
    hide.click();
    assert.equal(s.C.slotById("b").visible, false);
    assert.ok(rows()[0].classList.contains("is-hidden"));
    assert.equal(s.doc.activeElement.getAttribute("aria-label"), "Show chat");
    btn(1, "Lock position").click();
    assert.equal(s.C.slotById("a").locked_position, true);
    assert.equal(btn(0, "Bring forward").disabled, true);
    btn(1, "Bring forward").click();
    assert.deepEqual(names(), ["alerts", "chat"]);
    rows()[1].querySelector(".mc-boxes__pick").click();
    assert.equal(s.C.state.selectedId, "b");
});

test("SCENES-GAP-6: a new resolution can take its boxes along, leave them, or not happen", async () => {
    const s = setup({ containers: { main: model({ slots: [slot("a", { x: 1500, y: 600, w: 300, h: 300 })] }) } });
    await containersMode(s);
    const pick = (value) => {
        const sel = s.$("mc-inspector-host").querySelector('[data-mc-section="canvas"] select');
        sel.value = value;
        fire(s.win, sel, "change");
    };
    pick("1280x720");
    await confirmDialog(s, true);
    const a = () => plain(s.C.slotById("a"));
    assert.deepEqual([s.C.state.model.width, a().x, a().y, a().w, a().h], [1280, 1000, 400, 200, 200]);
    s.C.undo();
    assert.deepEqual([s.C.state.model.width, a().x], [1920, 1500], "one undo step for all of it");
    pick("1280x720");
    await confirmDialog(s, false);
    assert.deepEqual([s.C.state.model.width, a().x], [1280, 1500]);
    pick("1920x1080");
    await settle();
    fire(s.win, s.doc, "keydown", { key: "Escape" });
    await settle();
    assert.equal(s.C.state.model.width, 1280);
    assert.equal(s.$("mc-inspector-host").querySelector('[data-mc-section="canvas"] select').value, "1280x720");
});

test("SCENES-GAP-7: duplicating and deleting another scene leaves the open one alone", async () => {
    const s = setup();
    await containersMode(s);
    let changes = 0;
    s.doc.addEventListener("spore-studio:scenes-changed", () => { changes += 1; });
    const E = s.win.MycelianContainerEditor;
    E.duplicateScene("side", "Side");
    await settle();
    const form = s.doc.querySelector(".ss-create-overlay");
    assert.deepEqual(form.querySelectorAll("input").map((i) => i.value), ["Side copy", "side_copy"]);
    form.querySelectorAll(".ss-modal__foot button")[1].click();
    await settle();
    assert.deepEqual(posts(s, "/containers/duplicate"), [{ route: "side", name: "Side copy", new_route: "side_copy" }]);
    const gone = E.deleteScene("side");
    await confirmDialog(s, true);
    assert.equal(await gone, true);
    assert.equal(s.C.state.savedRoute, "main");
    assert.equal(changes, 2);
});
