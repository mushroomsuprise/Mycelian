// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/spore_studio/walkthrough.js on the real editor.html markup: first-run
// prompt and "seen" prefs (localStorage + server), the step state machine (Next/Back/Skip/keys),
// what each step opens (side panel, inspector tab, Template settings, Scenes), the selected or
// sample block the inspector steps need, spotlight, extra rings and card placement. The last
// tests boot the whole editor so every step's target is checked against the live page.

import test from "node:test";
import assert from "node:assert/strict";
import { makeFetch, makeWindow, loadScript, fire, settle } from "./helpers/env.mjs";
import { makeStudioWindow, fireDomReady } from "./helpers/studio.mjs";
import { bootEditor, API } from "./helpers/editor_env.mjs";

const PREFS = "/api/spore-studio/ui-prefs";
const WALKTHROUGH = "assets/default_assets/spore_studio/walkthrough.js";
const STEP_IDS = ["welcome", "add", "canvas", "floatbar", "design", "behavior", "motion", "layers", "settings", "save", "search", "scenes"];

// Stand-in for container_editor.js: the mode buttons flip the root class and announce it.
function wireModes(win) {
    const doc = win.document;
    const root = doc.getElementById("ss-root");
    const to = (mode) => () => {
        root.classList.toggle("ss-root--containers", mode === "containers");
        doc.dispatchEvent(new win.CustomEvent("spore-studio:mode", { detail: { mode } }));
    };
    doc.getElementById("ss-mode-containers").addEventListener("click", to("containers"));
    doc.getElementById("ss-mode-templates").addEventListener("click", to("templates"));
}

function setup(opts = {}) {
    const fetch = makeFetch([[PREFS, opts.prefs !== undefined ? opts.prefs : {}]]);
    const { win, internals } = makeStudioWindow({ scripts: ["studio_shell.js", "walkthrough.js"], fetch, localStorage: opts.localStorage, innerWidth: opts.innerWidth || 1600, innerHeight: opts.innerHeight || 900 });
    const W = internals.walkthrough;
    const doc = win.document;
    internals.studio_shell.init();
    wireModes(win);
    // stand-in for editor.js setupTabs: a clicked inspector tab becomes the active one
    for (const tab of doc.querySelectorAll(".ss-tab")) {
        tab.addEventListener("click", () => {
            for (const t of doc.querySelectorAll(".ss-tab")) { t.classList.remove("active"); }
            tab.classList.add("active");
        });
    }
    return { win, W, doc, fetch, clock: win.__clock, shell: win.SporeStudioShell };
}
const card = (doc) => doc.querySelector(".ss-tour-card");
const tour = (doc, what) => card(doc).querySelector("[data-tour=" + what + "]");
const frames = (clock) => clock.tick(40);
const stepId = (doc) => card(doc).dataset.step;
const selectorsOf = (step) => (step.sels || []).concat(step.also || [], step.fallback || [], step.dock ? [step.dock] : [], step.clip ? [step.clip] : []);
// DOM nodes are compared with === (a failing assert.equal would try to print the whole fake DOM).
// Present only once a block is selected (studio_floatbar.js builds the bar, editor.js marks the block).
const LIVE_ONLY = new Set(["#ss-floatbar", "#ss-stage .ss-element.selected"]);

test("twelve short steps, each pointing at markup in editor.html and at things the shell can open", () => {
    const { W, doc, shell } = setup();
    assert.deepEqual(JSON.parse(JSON.stringify(W.STEPS.map((s) => s.id))), STEP_IDS);
    for (const step of W.STEPS) {
        assert.ok(["templates", "containers"].includes(step.mode), step.id);
        assert.ok(step.title && step.body, step.id);
        assert.ok(step.body.length <= 200, step.id + " is short: " + step.body.length);
        assert.ok(step.sels && step.sels.length, step.id + " rings something");
        for (const sel of selectorsOf(step)) {
            if (LIVE_ONLY.has(sel)) { continue; }
            assert.ok(doc.querySelector(sel), step.id + ": " + sel);
        }
        if (step.panel) { assert.ok(["add", "layers", "media"].includes(step.panel), step.id); }
        if (step.settings) { assert.ok(doc.querySelector('.ss-sheet__section[data-section="' + step.settings + '"]'), step.id); }
        if (step.inspector) { assert.equal(shell.showInspectorTab(step.inspector), true, step.id); }
    }
    // Plain words: Live data and the old rules are one list of Rules on the Behavior tab now.
    assert.ok(!W.STEPS.some((s) => /data feed|live data/i.test(s.body + " " + ((s.empty && s.empty.body) || ""))));
    assert.match(W.STEPS.find((s) => s.id === "design").body, /Transformations, Outputs/);
    const behavior = W.STEPS.find((s) => s.id === "behavior");
    assert.match(behavior.body, /rules/);
    assert.match(behavior.body, /Source, Filter, Value, Action/);
    assert.match(behavior.empty.body, /lists its rules/);
    // The Scenes step rings the visible simulate buttons, not the hidden <select>.
    const scenes = W.STEPS.find((s) => s.id === "scenes");
    assert.ok(!selectorsOf(scenes).includes("#mc-simulate"));
    assert.ok(doc.querySelector(scenes.also[0]).contains(doc.getElementById("mc-simulate-seg")));
});

test("shortcut hints name Mac keys on a Mac and Ctrl elsewhere", () => {
    const body = (W, id) => W.STEPS.find((s) => s.id === id).body;
    const { W } = setup(); // the test navigator is MacIntel
    assert.match(body(W, "save"), /\(⌘S\)/);
    assert.match(body(W, "search"), /Press ⌘K/);
    const pc = makeStudioWindow({
        scripts: ["walkthrough.js"], fetch: makeFetch([[PREFS, {}]]),
        extra: { navigator: { platform: "Win32", userAgent: "x", language: "en-US", languages: ["en-US"] } },
    });
    assert.match(body(pc.internals.walkthrough, "save"), /\(Ctrl\+S\)/);
    assert.match(body(pc.internals.walkthrough, "search"), /Press Ctrl\+K/);
});

test("checkSeen: localStorage wins, otherwise the server prefs decide", async () => {
    assert.equal(await setup({ localStorage: { "mycelian-spore-tour-seen": "1" } }).W.checkSeen(), true);
    const s = setup({ prefs: { "mycelian-spore-tour-seen": true } });
    assert.equal(await s.W.checkSeen(), true);
    assert.equal(s.fetch.calls[0].url, PREFS);
    assert.equal(await setup({ prefs: {} }).W.checkSeen(), false);
    assert.equal(await setup({ prefs: null }).W.checkSeen(), false);
    assert.equal(await setup({ prefs: { status: 500, body: {} } }).W.checkSeen(), false);
    assert.equal(await setup({ prefs: new Error("offline") }).W.checkSeen(), false);
    const broken = setup();
    Object.defineProperty(broken.win, "localStorage", { get() { throw new Error("denied"); }, configurable: true });
    assert.equal(await broken.W.checkSeen(), false);
});

test("markSeen stores the flag locally and posts it to the server, ignoring failures", async () => {
    const { W, win, fetch } = setup({ prefs: new Error("offline") });
    W.markSeen();
    await settle();
    assert.equal(win.localStorage.getItem("mycelian-spore-tour-seen"), "1");
    const post = fetch.calls.find((c) => c.method === "POST");
    assert.equal(post.url, PREFS);
    assert.deepEqual(JSON.parse(post.body), { "mycelian-spore-tour-seen": true });
    assert.equal(post.init.headers["Content-Type"], "application/json");
    Object.defineProperty(win, "localStorage", { get() { throw new Error("denied"); }, configurable: true });
    win.fetch = () => { throw new Error("sync"); };
    assert.doesNotThrow(() => W.markSeen());
});

test("first run offers the tour after 700ms; just showing it does not mark it seen", async () => {
    const { W, doc, clock, win, fetch } = setup();
    W.init();
    clock.tick(699);
    await settle();
    assert.equal(doc.getElementById("ss-tour-prompt"), null);
    clock.tick(1);
    await settle();
    const prompt = doc.getElementById("ss-tour-prompt");
    assert.ok(prompt);
    assert.match(prompt.textContent, /New here\?/);
    assert.equal(win.localStorage.getItem("mycelian-spore-tour-seen"), null);
    assert.ok(!fetch.calls.some((c) => c.method === "POST"));
    // a second offer does not duplicate the prompt
    W.offerFirstRun();
    await settle();
    assert.equal(doc.querySelectorAll("#ss-tour-prompt").length, 1);
});

test("no prompt when already seen; 'Not now' removes the prompt", async () => {
    const seen = setup({ prefs: { "mycelian-spore-tour-seen": true } });
    seen.W.offerFirstRun();
    await settle();
    assert.equal(seen.doc.getElementById("ss-tour-prompt"), null);

    const { W, doc } = setup();
    W.offerFirstRun();
    await settle();
    doc.querySelector("#ss-tour-prompt [data-act=later]").click();
    assert.equal(doc.getElementById("ss-tour-prompt"), null);
    assert.ok((doc.querySelector(".ss-tour-card")) === null, "tour not started");
});

test("'Start tour' from the prompt runs the tour; the Tour button works after DOMContentLoaded", async () => {
    const { W, doc, win } = setup();
    W.offerFirstRun();
    await settle();
    doc.querySelector("#ss-tour-prompt [data-act=start]").click();
    assert.equal(doc.getElementById("ss-tour-prompt"), null);
    assert.ok(doc.body.classList.contains("ss-tour-running"));
    fire(win, doc.body, "keydown", { key: "Escape" });

    const s2 = setup({ localStorage: { "mycelian-spore-tour-seen": "1" } });
    fireDomReady(s2.win);
    s2.doc.getElementById("ss-btn-tour").click();
    assert.ok(s2.doc.body.classList.contains("ss-tour-running"));
});

test("VS3: the prompt is a named dialog that takes focus, and Not now / Escape give it back", async () => {
    const { W, doc, win } = setup();
    const save = doc.getElementById("ss-btn-save");
    save.focus();
    W.offerFirstRun();
    await settle();
    const prompt = doc.getElementById("ss-tour-prompt");
    assert.equal(prompt.getAttribute("role"), "dialog");
    assert.equal(prompt.getAttribute("aria-label"), "Take the tour?");
    assert.match(doc.getElementById(prompt.getAttribute("aria-describedby")).textContent, /^New here\?/);
    assert.ok(doc.activeElement === prompt.querySelector("[data-act=start]"), "Start tour has focus");
    prompt.querySelector("[data-act=later]").focus();
    prompt.querySelector("[data-act=later]").click();
    assert.equal(doc.getElementById("ss-tour-prompt"), null);
    assert.ok(doc.activeElement === save, "back where it was, not <body>");

    // Escape closes it for now (offered again next time) and gives focus back too
    win.localStorage.removeItem("mycelian-spore-tour-seen");
    W.offerFirstRun();
    await settle();
    const esc = fire(win, doc.getElementById("ss-tour-prompt").querySelector("[data-act=start]"), "keydown", { key: "Escape" });
    assert.ok(esc.defaultPrevented);
    assert.equal(doc.getElementById("ss-tour-prompt"), null);
    assert.equal(win.localStorage.getItem("mycelian-spore-tour-seen"), null, "Escape doesn't count as seen");
    assert.ok(doc.activeElement === save);

    // Nothing focused before: the ⋯ menu (no home screen or canvas here), never <body>
    save.blur();
    W.offerFirstRun();
    await settle();
    doc.querySelector("#ss-tour-prompt [data-act=later]").click();
    assert.ok(doc.activeElement === doc.getElementById("ss-btn-more"));
});

test("VS3: the prompt doesn't take focus from a field being typed in", async () => {
    const { W, doc } = setup();
    const field = doc.getElementById("ss-block-search");
    field.focus();
    W.offerFirstRun();
    await settle();
    assert.ok(doc.getElementById("ss-tour-prompt"));
    assert.ok(doc.activeElement === field);
});

test("VS4: with nothing open, the canvas, toolbar and inspector steps say what will be there and ring a real area", () => {
    const { W, win, doc, clock } = setup();
    win.SporeStudioEditor = { model: () => null };
    doc.getElementById("ss-canvas-wrap")._rect = { left: 60, top: 56, width: 880, height: 740 };
    W.startTour();
    for (const id of ["canvas", "floatbar", "design", "behavior", "motion"]) {
        while (stepId(doc) !== id) { tour(doc, "next").click(); }
        frames(clock);
        const step = W.STEPS.find((s) => s.id === id);
        assert.ok(step.empty, id + " has a nothing-open variant");
        assert.ok(step.empty.body.length <= 200, id + " is short");
        assert.equal(tour(doc, "body").textContent, step.empty.body);
        assert.match(step.empty.body, /^(Your template's canvas shows here once|Once )/, id + " says it needs a template or block");
        if (id === "canvas" || id === "floatbar") {
            const spot = doc.querySelector(".ss-tour-spot");
            assert.deepEqual([spot.style.display, spot.style.left, spot.style.top], ["block", "54px", "50px"], id + " rings the canvas area");
        }
    }
    W.endTour();
});

const seenFlag = (win) => win.localStorage.getItem("mycelian-spore-tour-seen");

test("K5: only finishing, Skip or 'Not now' mark the tour seen; Escape does not", async () => {
    const esc = setup();
    esc.W.startTour();
    assert.equal(seenFlag(esc.win), null, "starting does not mark it");
    tour(esc.doc, "next").click();
    tour(esc.doc, "next").click();
    fire(esc.win, esc.doc.body, "keydown", { key: "Escape" });
    assert.ok(!esc.doc.body.classList.contains("ss-tour-running"));
    assert.equal(seenFlag(esc.win), null, "Escape part-way still offers it next time");
    assert.ok(!esc.fetch.calls.some((c) => c.method === "POST"));

    const skip = setup();
    skip.W.startTour();
    tour(skip.doc, "skip").click();
    assert.equal(seenFlag(skip.win), "1");

    const done = setup();
    done.W.startTour();
    for (let i = 0; i < done.W.STEPS.length; i++) { tour(done.doc, "next").click(); }
    assert.ok(!done.doc.body.classList.contains("ss-tour-running"));
    assert.equal(seenFlag(done.win), "1");

    const later = setup();
    later.W.offerFirstRun();
    await settle();
    later.doc.querySelector("#ss-tour-prompt [data-act=later]").click();
    assert.equal(seenFlag(later.win), "1");
});

test("the card takes focus, Tab stays inside it, and focus returns afterwards", () => {
    const { W, doc, win } = setup();
    const tourBtn = doc.getElementById("ss-btn-tour");
    tourBtn.focus();
    W.startTour();
    assert.ok(doc.activeElement === tour(doc, "next"));
    assert.equal(card(doc).getAttribute("role"), "dialog");
    const tab = fire(win, doc.body, "keydown", { key: "Tab" });
    assert.ok(tab.defaultPrevented);
    assert.ok(doc.activeElement === tour(doc, "skip"), "Back is disabled on step 1, so Tab wraps to Skip");
    fire(win, doc.body, "keydown", { key: "Tab", shiftKey: true });
    assert.ok(doc.activeElement === tour(doc, "next"));
    // Enter with focus somewhere behind the blocker is swallowed and focus comes back
    doc.getElementById("ss-btn-save").focus();
    const enter = fire(win, doc.body, "keydown", { key: "Enter" });
    assert.ok(enter.defaultPrevented);
    assert.ok(doc.activeElement === tour(doc, "next"));
    fire(win, doc.body, "keydown", { key: "Escape" });
    assert.ok(doc.activeElement === tourBtn);
});

test("the settings step takes focus back from the sheet once it has opened", () => {
    const { W, doc, clock, shell } = setup();
    W.startTour();
    while (stepId(doc) !== "settings") { tour(doc, "next").click(); }
    assert.ok(shell.settingsOpen());
    clock.tick(50); // the sheet focuses its first field (30ms) and its nav item (45ms)
    assert.ok(doc.getElementById("ss-settings").contains(doc.activeElement), "the sheet grabbed focus");
    clock.tick(40);
    assert.ok(doc.activeElement === tour(doc, "next"), "the card has it again at 80ms");
    W.endTour();
    assert.ok(!shell.settingsOpen(), "the sheet closes with the tour");
});

test("with nothing open the settings step rings the rail's Settings and the ⋯ menu and says it opens once a template is open", () => {
    const { W, win, doc, clock, shell } = setup();
    let open = null;
    win.SporeStudioEditor = { model: () => open };
    doc.getElementById("ss-rail-settings")._rect = { left: 4, top: 300, width: 56, height: 60 };
    doc.getElementById("ss-btn-more")._rect = { left: 1500, top: 8, width: 32, height: 32 };
    W.startTour();
    while (stepId(doc) !== "settings") { tour(doc, "next").click(); }
    frames(clock);
    assert.equal(shell.settingsOpen(), false, "no sheet to open");
    assert.match(tour(doc, "body").textContent, /^Once a template is open, Settings in the rail \(or Template settings in the ⋯ menu\)/);
    assert.ok(tour(doc, "body").textContent.length <= 260);
    const spot = doc.querySelector(".ss-tour-spot");
    assert.deepEqual([spot.style.display, spot.style.left, spot.style.top], ["block", "2px", "294px"], "the rail's Settings item is ringed");
    const ring = doc.querySelector(".ss-tour-ring");
    assert.deepEqual([ring.style.display, ring.style.left, ring.style.top], ["block", "1496px", "4px"], "and the ⋯ menu");
    // The step itself is unchanged: with a template open it shows the sheet as before.
    assert.equal(W.STEPS.find((s) => s.id === "settings").settings, "general");
    tour(doc, "back").click();
    open = { template_name: "zz", elements: [] };
    tour(doc, "next").click();
    frames(clock);
    assert.equal(shell.settingsOpen(), true);
    assert.match(tour(doc, "body").textContent, /^Settings in the rail opens this/);
    W.endTour();
});

test("TB6: unsaved container edits are confirmed before the tour layer appears", async () => {
    const { W, doc, win } = setup();
    let dirty = true;
    let discarded = 0;
    win.MycelianContainerEditor = { isDirty: () => dirty, discard: () => { discarded++; dirty = false; } };
    W.startTour();
    assert.ok(!doc.body.classList.contains("ss-tour-running"), "no tour layer under the question");
    assert.match(doc.body.textContent, /Discard scene changes and start the tour\?/);
    [...doc.querySelectorAll("button")].find((b) => b.textContent === "Keep editing").click();
    await settle();
    assert.ok(!doc.body.classList.contains("ss-tour-running"));
    assert.equal(discarded, 0);
    W.startTour();
    [...doc.querySelectorAll("button")].find((b) => b.textContent === "Discard and start tour").click();
    await settle();
    assert.equal(discarded, 1);
    assert.ok(doc.body.classList.contains("ss-tour-running"));
});

test("XC15: a step is measured again after its target fills in", () => {
    const { W, doc, clock } = setup();
    W.startTour();
    while (stepId(doc) !== "scenes") { tour(doc, "next").click(); }
    const lib = doc.getElementById("mc-library");
    lib._rect = { left: 60, top: 100, width: 200, height: 10 };
    frames(clock);
    const spot = doc.querySelector(".ss-tour-spot");
    assert.equal(spot.style.height, "22px");
    lib._rect = { left: 60, top: 100, width: 200, height: 400 }; // the list loaded
    clock.tick(350);
    assert.equal(spot.style.height, "412px");
    W.endTour();
});

test("init copes with a page without the Tour button", () => {
    const { W, doc } = setup();
    doc.getElementById("ss-btn-tour").remove();
    assert.doesNotThrow(() => W.init());
});

test("startTour shows step 1 with counter, disabled Back and the blocker", () => {
    const { W, doc, clock } = setup();
    doc.querySelector("#ss-rail")._rect = { left: 10, top: 10, width: 200, height: 40 };
    W.startTour();
    assert.equal(doc.querySelector(".ss-tour-blocker").style.display, "block");
    assert.equal(card(doc).style.display, "block");
    assert.equal(tour(doc, "title").textContent, "Welcome to Spore Studio");
    assert.equal(tour(doc, "count").textContent, "1 of 12");
    assert.equal(card(doc).dataset.step, "welcome");
    assert.equal(tour(doc, "back").disabled, true);
    assert.equal(tour(doc, "next").textContent, "Next");
    frames(clock);
    const spot = doc.querySelector(".ss-tour-spot");
    assert.equal(spot.style.display, "block");
    assert.deepEqual([spot.style.top, spot.style.left, spot.style.width, spot.style.height], ["4px", "4px", "212px", "52px"]);
    // card goes to the right of a left-side highlight
    assert.equal(card(doc).style.left, (4 + 212 + 14) + "px");
    assert.equal(card(doc).style.transform, "none");
    W.startTour(); // already running: no second set of nodes
    assert.equal(doc.querySelectorAll(".ss-tour-card").length, 1);
});

test("blocker swallows clicks", () => {
    const { W, doc, win } = setup();
    W.startTour();
    const blocker = doc.querySelector(".ss-tour-blocker");
    const md = fire(win, blocker, "mousedown");
    const ck = fire(win, blocker, "click");
    assert.ok(md.defaultPrevented && ck.defaultPrevented);
});

test("Next/Back/arrow keys walk the steps, opening what each one shows; Done puts everything back", () => {
    const { W, doc, win, shell } = setup();
    const root = doc.getElementById("ss-root");
    shell.showInspectorTab("behavior"); // the person was on Behavior with Media open
    shell.openPanel("media");
    W.startTour();
    const seen = {};
    tour(doc, "next").click();
    assert.equal(tour(doc, "count").textContent, "2 of 12");
    assert.equal(tour(doc, "back").disabled, false);
    tour(doc, "back").click();
    assert.equal(tour(doc, "count").textContent, "1 of 12");
    fire(win, doc.body, "keydown", { key: "ArrowLeft" }); // already at the start
    assert.equal(tour(doc, "count").textContent, "1 of 12");
    for (let i = 0; i < W.STEPS.length; i++) {
        const id = stepId(doc);
        seen[id] = {
            panel: shell.activePanel(), tab: shell.activeInspectorTab(), sheet: shell.settingsOpen() ? shell.settingsSection() : null,
            scenes: root.classList.contains("ss-root--containers"), title: tour(doc, "title").textContent,
        };
        if (i < W.STEPS.length - 1) { fire(win, doc.body, "keydown", { key: i % 2 ? "ArrowRight" : "x" }); }
        if (i % 2 === 0 && i < W.STEPS.length - 1) { tour(doc, "next").click(); } // "x" is ignored; Next moves on
    }
    assert.deepEqual(Object.keys(seen), STEP_IDS);
    assert.equal(seen.add.panel, "add");
    assert.equal(seen.layers.panel, "layers");
    assert.equal(seen.design.tab, "design");
    assert.equal(seen.behavior.tab, "behavior");
    assert.equal(seen.motion.tab, "motion");
    assert.equal(seen.settings.sheet, "general");
    assert.equal(doc.getElementById("ss-settings-general").hidden, false);
    for (const id of STEP_IDS.filter((x) => x !== "settings")) { assert.equal(seen[id].sheet, null, id + ": sheet closed"); }
    for (const id of STEP_IDS) { assert.equal(seen[id].scenes, id === "scenes", id + ": mode"); }
    assert.equal(tour(doc, "next").textContent, "Done");
    tour(doc, "next").click();
    assert.ok(!doc.body.classList.contains("ss-tour-running"));
    assert.equal(card(doc).style.display, "none");
    assert.equal(doc.querySelector(".ss-tour-spot").style.display, "none");
    assert.ok(!root.classList.contains("ss-root--containers"), "back to templates mode");
    assert.equal(shell.activeInspectorTab(), "behavior", "original tab restored");
    assert.equal(shell.activePanel(), "media", "original panel restored");
    // keys after the end do nothing
    fire(win, doc.body, "keydown", { key: "ArrowRight" });
    W.onKey({ key: "Escape", preventDefault() { throw new Error("should not run"); } });
});

test("a collapsed panel stays collapsed afterwards; steps without a panel leave a docked one alone", () => {
    const { W, doc, shell } = setup();
    shell.collapsePanel();
    W.startTour();
    tour(doc, "next").click(); // Add
    assert.equal(shell.activePanel(), "add");
    tour(doc, "next").click(); // Canvas: wide window, the docked panel stays put
    assert.equal(shell.activePanel(), "add");
    W.endTour();
    assert.equal(shell.activePanel(), null);
});

test("narrow window (1280): the floating panel closes for steps that don't use it", () => {
    const { W, doc, shell } = setup({ innerWidth: 1280, innerHeight: 800 });
    assert.ok(doc.getElementById("ss-root").classList.contains("ss-root--narrow"));
    W.startTour();
    assert.equal(shell.activePanel(), null, "welcome: rail only");
    tour(doc, "next").click();
    assert.equal(shell.activePanel(), "add");
    tour(doc, "next").click();
    assert.equal(shell.activePanel(), null, "canvas: the overlay is out of the way");
    while (stepId(doc) !== "layers") { tour(doc, "next").click(); }
    assert.equal(shell.activePanel(), "layers");
    tour(doc, "next").click();
    assert.equal(shell.activePanel(), null, "settings");
    W.endTour();
    assert.equal(shell.activePanel(), null);
});

test("Skip ends the tour; starting in Scenes returns there with the scene library as it was", () => {
    const { W, doc, shell } = setup();
    const root = doc.getElementById("ss-root");
    doc.getElementById("ss-mode-containers").click();
    W.startTour();
    assert.ok(!root.classList.contains("ss-root--containers"), "tour starts in templates");
    tour(doc, "skip").click();
    assert.ok(root.classList.contains("ss-root--containers"));
    assert.ok(!root.classList.contains("ss-root--panel-collapsed"), "library still showing");
    W.endTour(); // second end is a no-op
    // Collapsed library before the tour: collapsed after it.
    shell.collapsePanel();
    W.startTour();
    while (stepId(doc) !== "scenes") { tour(doc, "next").click(); }
    assert.ok(!root.classList.contains("ss-root--panel-collapsed"), "the Scenes step shows the library");
    tour(doc, "next").click();
    assert.ok(root.classList.contains("ss-root--containers"));
    assert.ok(root.classList.contains("ss-root--panel-collapsed"));
});

test("the home screen steps aside for the tour and comes back after (Tour button or prompt)", async () => {
    const { W, doc, shell, win } = setup();
    W.init();
    shell.showHome();
    doc.getElementById("ss-btn-tour").click();
    assert.ok(doc.body.classList.contains("ss-tour-running"));
    assert.equal(shell.homeVisible(), false);
    fire(win, doc.body, "keydown", { key: "Escape" });
    assert.equal(shell.homeVisible(), true);
    // A listener that hides home before the tour's own (studio_home.js does) doesn't lose it.
    doc.getElementById("ss-btn-tour").addEventListener("click", () => shell.hideHome(), true);
    doc.getElementById("ss-btn-tour").click();
    assert.equal(shell.homeVisible(), false);
    W.endTour();
    assert.equal(shell.homeVisible(), true);
});

test("steps without a visible target centre the card", () => {
    const { W, doc, clock } = setup();
    W.startTour();
    frames(clock);
    assert.equal(doc.querySelector(".ss-tour-spot").style.display, "none");
    assert.equal(card(doc).style.top, "80px");
    assert.equal(card(doc).style.left, "50%");
    assert.equal(card(doc).style.transform, "translateX(-50%)");
});

test("a step's second ring (also) is drawn beside the spotlight and cleared on the next step", () => {
    const { W, doc, clock } = setup();
    doc.getElementById("ss-cmdk-open")._rect = { left: 600, top: 8, width: 380, height: 36 };
    doc.getElementById("ss-rail-help")._rect = { left: 4, top: 820, width: 56, height: 60 };
    W.startTour();
    while (stepId(doc) !== "search") { tour(doc, "next").click(); }
    frames(clock);
    const ring = doc.querySelector(".ss-tour-ring");
    assert.equal(ring.style.display, "block");
    assert.deepEqual([ring.style.left, ring.style.top, ring.style.width, ring.style.height], ["2px", "816px", "62px", "68px"]);
    assert.equal(doc.querySelector(".ss-tour-spot").style.top, "2px", "the main ring stays on screen");
    tour(doc, "back").click();
    frames(clock);
    assert.equal(ring.style.display, "none");
    tour(doc, "next").click();
    frames(clock);
    assert.equal(ring.style.display, "block");
    W.endTour();
    assert.equal(ring.style.display, "none");
});

test("the floating-toolbar step rings the bar and the block, clipped to the canvas, else the stage", () => {
    const { W, doc, clock } = setup();
    doc.getElementById("ss-canvas-wrap")._rect = { left: 360, top: 56, width: 1000, height: 800 };
    doc.getElementById("ss-stage")._rect = { left: 400, top: 300, width: 850, height: 200 };
    W.startTour();
    while (stepId(doc) !== "floatbar") { tour(doc, "next").click(); }
    frames(clock);
    const spot = doc.querySelector(".ss-tour-spot");
    assert.deepEqual([spot.style.left, spot.style.top, spot.style.width], ["394px", "294px", "862px"], "no bar, no selection: the stage");
    const bar = doc.createElement("div");
    bar.id = "ss-floatbar";
    bar._rect = { left: 300, top: 250, width: 500, height: 38 }; // pokes out of the canvas on the left
    doc.querySelector(".ss-panel-canvas").appendChild(bar);
    const block = doc.createElement("div");
    block.className = "ss-element selected";
    block._rect = { left: 420, top: 300, width: 140, height: 70 };
    doc.getElementById("ss-stage").appendChild(block);
    win(doc).dispatchEvent(new (win(doc).Event)("resize"));
    assert.deepEqual([spot.style.left, spot.style.top, spot.style.width, spot.style.height], ["354px", "244px", "452px", "132px"]);
    W.endTour();
});
const win = (doc) => doc.defaultView;

test("resize re-places the spotlight while running", () => {
    const { W, doc, win, clock } = setup();
    W.startTour();
    frames(clock);
    doc.querySelector("#ss-rail")._rect = { left: 100, top: 100, width: 50, height: 50 };
    win.dispatchEvent(new win.Event("resize"));
    assert.equal(doc.querySelector(".ss-tour-spot").style.top, "94px");
    W.endTour();
    doc.querySelector("#ss-rail")._rect = { left: 300, top: 300, width: 50, height: 50 };
    W.onReflow();
    assert.equal(doc.querySelector(".ss-tour-spot").style.top, "94px");
});

test("unionRect merges several targets; clipRect and padded keep rings on screen", () => {
    const { W, doc } = setup({ innerWidth: 1000, innerHeight: 800 });
    doc.getElementById("ss-btn-undo")._rect = { left: 100, top: 20, width: 30, height: 30 };
    doc.getElementById("ss-btn-redo")._rect = { left: 140, top: 10, width: 30, height: 20 };
    assert.deepEqual(JSON.parse(JSON.stringify(W.unionRect(["#ss-btn-undo", "#ss-btn-redo", "#missing", "#ss-btn-save"]))),
        { top: 10, left: 100, right: 170, bottom: 50, width: 70, height: 40 });
    assert.equal(W.unionRect([]), null);
    assert.equal(W.unionRect(), null);
    assert.equal(W.visibleRect(null), null);
    const r = W.box({ left: -50, top: 700, right: 300, bottom: 900 });
    assert.deepEqual(JSON.parse(JSON.stringify(W.clipRect(r))), { top: 700, left: 0, right: 300, bottom: 800, width: 300, height: 100 });
    assert.deepEqual(JSON.parse(JSON.stringify(W.clipRect(r, { left: 100, top: 0, right: 200, bottom: 750 }))), { top: 700, left: 100, right: 200, bottom: 750, width: 100, height: 50 });
    assert.equal(W.clipRect(r, { left: 400, top: 0, right: 500, bottom: 800 }), null, "nothing left");
    assert.equal(W.clipRect(null), null);
    assert.deepEqual(JSON.parse(JSON.stringify(W.padded(W.box({ left: 0, top: 50, right: 70, bottom: 800 }), 6))), { top: 44, left: 2, right: 76, bottom: 798, width: 74, height: 754 });
});

test("placeCard picks right, left, below, above, avoids extra rings, docks, then sits inside a huge highlight", () => {
    const { W, doc } = setup({ innerWidth: 1000, innerHeight: 800 });
    W.ensureNodes();
    const c = card(doc);
    c._rect = { width: 300, height: 100 };
    const at = (rect, avoid, dock) => { W.placeCard(Object.assign({ width: rect.right - rect.left, height: rect.bottom - rect.top }, rect), avoid, dock); return [c.style.left, c.style.top]; };
    assert.deepEqual(at({ left: 10, right: 110, top: 100, bottom: 200 }), ["124px", "100px"], "right of a left-half target");
    assert.deepEqual(at({ left: 800, right: 900, top: 100, bottom: 200 }), ["486px", "100px"], "left of a right-half target");
    assert.deepEqual(at({ left: 10, right: 990, top: 100, bottom: 200 }), ["10px", "214px"], "below a full-width bar");
    assert.deepEqual(at({ left: 10, right: 990, top: 600, bottom: 780 }), ["10px", "486px"], "above when below has no room");
    assert.deepEqual(at({ left: 10, right: 110, top: 100, bottom: 200 }, [{ left: 150, right: 200, top: 120, bottom: 160 }]), ["10px", "214px"], "below when the right side holds a second ring");
    assert.deepEqual(at({ left: 10, right: 110, top: 100, bottom: 200 }, [{ left: 0, right: 1000, top: 0, bottom: 800 }]), ["124px", "100px"], "nothing is clear: the first fit wins");
    assert.deepEqual(at({ left: 0, right: 1000, top: 0, bottom: 800 }, [], { left: 100, top: 60, right: 900, bottom: 700 }), ["586px", "74px"], "docked in the dock's top-right corner");
    assert.deepEqual(at({ left: 0, right: 1000, top: 0, bottom: 800 }), ["686px", "686px"], "inside, bottom-right");
    assert.equal(W.clamp(5, 10, 20), 10);
    assert.equal(W.clamp(25, 10, 20), 20);
    c._rect = null;
    assert.deepEqual(at({ left: 10, right: 110, top: 100, bottom: 200 }), ["124px", "70px"], "default 340x160 card");
});

test("goMode handles a missing button; currentMode without a root", () => {
    const { W, doc } = setup();
    doc.getElementById("ss-mode-containers").remove();
    W.goMode("containers");
    assert.equal(W.currentMode(), "templates");
    doc.getElementById("ss-root").remove();
    assert.equal(W.currentMode(), "templates");
    assert.equal(W.narrow(), false);
    assert.equal(W.panelCollapsed(), false);
});

test("without the editor (no template open) the inspector steps just ring what is there", () => {
    const { W, doc, clock } = setup();
    doc.getElementById("ss-stage")._rect = { left: 400, top: 300, width: 850, height: 200 };
    W.startTour();
    for (const id of ["floatbar", "design", "behavior", "motion"]) {
        while (stepId(doc) !== id) { tour(doc, "next").click(); }
        frames(clock);
    }
    assert.ok(doc.body.classList.contains("ss-tour-running"));
    W.endTour();
});

test("on an already-loaded page init runs immediately", async () => {
    const win = makeWindow({ fetch: makeFetch([[PREFS, {}]]) });
    win.document.body.innerHTML = '<button id="ss-btn-tour">Tour</button>';
    loadScript(win, WALKTHROUGH);
    win.__clock.tick(700);
    await settle();
    assert.ok(win.document.getElementById("ss-tour-prompt"));
});

/* ------------------------------------------------------------------ on the whole editor */

async function bootWithTour(opts) {
    const s = await bootEditor(opts);
    wireModes(s.win);
    const W = loadScript(s.win, WALKTHROUGH, { key: "__internals_walkthrough" }).internals;
    return Object.assign(s, { W });
}

// Walk every step, checking that each target is in the page at the moment it is shown.
// loose: a step may ring its fallback instead (nothing can be selected in the template).
async function walk(s, onStep, loose) {
    const { W, doc } = s;
    W.startTour();
    for (let i = 0; i < W.STEPS.length; i++) {
        const step = W.STEPS[i];
        assert.equal(stepId(doc), step.id);
        await settle();
        if (loose) {
            assert.ok(step.sels.concat(step.fallback || []).some((sel) => doc.querySelector(sel)), step.id + " rings something");
        } else {
            for (const sel of step.sels.concat(step.also || [])) { assert.ok(doc.querySelector(sel), step.id + ": " + sel + " is in the page"); }
        }
        if (onStep) { onStep(step); }
        tour(doc, "next").click();
    }
    assert.ok(!doc.body.classList.contains("ss-tour-running"));
}

test("whole editor: every step's target is there when shown; the person's block is used and nothing changes", async () => {
    const s = await bootWithTour({ template: "subcounter" });
    const { E, doc, win } = s;
    const before = { n: E.state.model.elements.length, hist: E.state.history.length, dirty: E.state.dirty, sel: E.state.selectedId };
    assert.equal(before.sel, null);
    const picked = new Set();
    await walk(s, (step) => {
        if (step.select) {
            assert.ok(E.state.selectedId, step.id + " has a selected block");
            assert.ok(doc.querySelector("#ss-stage .ss-element.selected"), step.id + ": the block is marked on the canvas");
            picked.add(E.state.selectedId);
        }
        if (step.inspector) { assert.equal(win.SporeStudioShell.activeInspectorTab(), step.inspector); }
        if (step.id === "floatbar") { assert.ok(doc.getElementById("ss-floatbar"), "the toolbar exists"); }
    });
    assert.equal(picked.size, 1, "one block for all the inspector steps");
    assert.equal(E.state.model.elements.length, before.n, "no block added");
    assert.equal(E.state.history.length, before.hist);
    assert.equal(E.state.dirty, before.dirty);
    assert.equal(E.state.selectedId, null, "nothing selected again, as before the tour");
});

test("whole editor: a selected block stays the one the tour talks about, and stays selected", async () => {
    const s = await bootWithTour({ template: "giveaway" });
    const { E, doc } = s;
    const id = E.state.model.elements[2].id;
    s.select(id);
    // On screen, so the tour keeps it.
    doc.querySelector('#ss-stage .ss-element[data-spore-id="' + id + '"]')._rect = { left: 500, top: 300, width: 100, height: 40 };
    s.$("#ss-canvas-wrap")._rect = { left: 360, top: 56, width: 1000, height: 800 };
    await walk(s, (step) => { if (step.select) { assert.equal(E.state.selectedId, id, step.id); } });
    assert.equal(E.state.selectedId, id);
});

test("whole editor: an empty template gets a sample block for the tour, gone afterwards without a trace", async () => {
    const blank = { template_name: "zz_blank", alert_system: "queue", design: { width: 800, height: 400 }, duration_seconds: 5,
        elements: [], advanced_js: "", streamdeck_options: { description: "", actions: {} }, dynamic_controls: { elements: [] } };
    const s = await bootWithTour({ template: "zz_blank", models: { zz_blank: blank } });
    const { E, doc, uiPrefs, fetch } = s;
    const before = { json: JSON.stringify(E.state.model), hist: E.state.history.length, fut: E.state.future.length };
    assert.equal(E.state.dirty, false);
    const recentBefore = s.win.localStorage.getItem("mycelian-spore-recent-blocks");
    let sampleId = null;
    await walk(s, (step) => {
        if (step.select) {
            assert.equal(E.state.model.elements.length, 1, step.id + ": the sample block is on the canvas");
            sampleId = sampleId || E.state.selectedId;
            assert.equal(E.state.selectedId, sampleId);
            assert.equal(E.state.model.elements[0].type, "text");
            assert.equal(E.state.dirty, false, "the sample is not an edit");
            assert.equal(E.state.history.length, before.hist, "no undo step for it");
            assert.equal(doc.getElementById("ss-dirty-indicator").textContent, "");
        }
    });
    assert.ok(sampleId);
    assert.equal(JSON.stringify(E.state.model), before.json, "the model is as it was");
    assert.equal(E.state.history.length, before.hist);
    assert.equal(E.state.future.length, before.fut);
    assert.equal(E.state.dirty, false);
    assert.ok(doc.getElementById("ss-dirty-indicator").classList.contains("is-saved"));
    assert.equal(E.state.selectedId, null);
    assert.equal(s.win.localStorage.getItem("mycelian-spore-recent-blocks"), recentBefore, "not in Recently used");
    assert.ok(!("mycelian-spore-recent-blocks" in uiPrefs));
    assert.ok(!fetch.calls.some((c) => c.method === "POST" && /recent-blocks/.test(c.body || "")));
    assert.equal(doc.querySelector('#ss-stage .ss-element[data-spore-id="' + sampleId + '"]'), null, "off the canvas");
});

test("whole editor: Escape mid-tour also takes the sample out; unsaved edits from before stay unsaved", async () => {
    const blank = { template_name: "zz_blank", alert_system: "queue", design: { width: 800, height: 400 }, duration_seconds: 5,
        elements: [], advanced_js: "", streamdeck_options: { description: "", actions: {} }, dynamic_controls: { elements: [] } };
    const s = await bootWithTour({ template: "zz_blank", models: { zz_blank: blank } });
    const { E, doc, win } = s;
    E.state.model.design.width = 900; // an edit the person hasn't saved
    E.pushHistory();
    E.modelTouch();
    const before = { json: JSON.stringify(E.state.model), hist: E.state.history.length, revision: E.state.revision };
    assert.equal(E.state.dirty, true);
    s.W.startTour();
    while (stepId(doc) !== "design") { tour(doc, "next").click(); }
    assert.equal(E.state.model.elements.length, 1);
    assert.equal(E.state.dirty, true, "still unsaved while the sample is in");
    fire(win, doc.body, "keydown", { key: "Escape" });
    assert.equal(JSON.stringify(E.state.model), before.json);
    assert.equal(E.state.history.length, before.hist);
    assert.equal(E.state.revision, before.revision);
    assert.equal(E.state.dirty, true);
    assert.equal(doc.getElementById("ss-dirty-indicator").textContent, "Unsaved changes");
    E.undo(); // the person's own edit is still the one Undo takes back
    assert.equal(E.state.model.design.width, 800);
});

test("whole editor: an empty legacy template gets no sample block (blocks can't be added to it)", async () => {
    const legacy = Object.assign(JSON.parse(JSON.stringify(API.models.follow)), { template_name: "zz_legacy", elements: [] });
    assert.ok(legacy.legacy);
    const s = await bootWithTour({ template: "zz_legacy", models: { zz_legacy: legacy } });
    const { E, doc } = s;
    await walk(s, (step) => {
        if (step.select) { assert.equal(E.state.model.elements.length, 0, step.id); }
        if (step.id === "floatbar") {
            assert.equal(doc.querySelector("#ss-stage .ss-element.selected"), null);
            assert.ok(!/Legacy templates can't take new blocks/.test(doc.body.textContent), "no warning");
        }
    }, true);
    assert.equal(E.state.model.elements.length, 0);
    assert.equal(E.state.dirty, false);
});
