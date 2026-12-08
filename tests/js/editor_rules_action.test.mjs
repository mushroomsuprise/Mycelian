// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// The Rule window's Action step, test panel and card words (editor.js): + New rule starts with no
// action, the rule's own actions come before "+ Add an action", the animation picker (Shake / Pop /
// Other), "(ms)" options in seconds, clamped numbers written back, "Add a row"'s one Row text
// control, amount keys cleaned when the kind changes, moving actions that change nothing, readable
// verbs and durations, and Send to preview / card ▶ running the window's draft in Preview.

import test from "node:test";
import assert from "node:assert/strict";
import { plain, settle } from "./helpers/env.mjs";
import { API, bootEditor, blankModel, setValue } from "./helpers/editor_env.mjs";

async function boot(extra = {}) {
    return bootEditor({ template: "zz", models: { zz: blankModel("zz", extra) } });
}

const dlg = (s) => s.doc.querySelector(".ss-fd");
const fd = (s, name) => dlg(s).querySelector('[data-fd="' + name + '"]');
const fdMain = (s) => dlg(s).querySelector(".ss-fd__main");
const fdTrace = (s) => fd(s, "trace").querySelectorAll("li").map((li) => li.textContent);
const actionCard = (s, i) => fdMain(s).querySelector('.ss-fd__action[data-action-index="' + i + '"]');
const opt = (s, i, key) => actionCard(s, i).querySelector('[data-opt="' + key + '"]');

/* The preview page as the editor sees it: loaded (after any reload Send asks for), socket up. */
function readyPreview(s) {
    s.$("#ss-preview-iframe").contentWindow = { document: { readyState: "complete" },
        location: { search: "?__preview_token=t&_cb=99999999999999" }, socket: { connected: true } };
}
async function run(s, rounds = 12) {
    for (let i = 0; i < rounds; i += 1) { s.clock.tick(300); await settle(); }
}
const posts = (s, part) => s.fetch.calls.filter((c) => c.url.includes(part)).map((c) => JSON.parse(c.body));

/* ------------------------------------------------------------------ new rule, layout */

test("+ New rule starts with no action; a recipe keeps its actions; a picked card is the only action", async () => {
    const s = await boot();
    const t = await s.add("image");
    s.E.openFeedDialog(t, null, { step: "action" });
    const w = s.E.feedDialog.work;
    assert.deepEqual(plain(w.actions), [], "no surprise default action (W3: Set the image from the user name)");
    assert.equal(fdMain(s).querySelector(".ss-fd__h").textContent, "Pick what this rule does");
    assert.equal(fd(s, "wait"), null, "no wait to set before there is an action");
    assert.ok(s.E.feedLocalProblems(t, w).includes("Nothing happens until an action is picked on the Action step."));
    fdMain(s).querySelector('.ss-fd__card[data-target="show_for"]').click();
    await settle();
    assert.deepEqual(plain(w.actions.map((a) => a.target)), ["show_for"]);
    assert.equal(s.doc.activeElement, actionCard(s, 0).querySelector('[data-fd="target"]'));
    // the actions come first; the list to add from folds behind "+ Add an action"
    assert.equal(fdMain(s).querySelector(".ss-fd__targets"), null);
    const kids = Array.from(fdMain(s).children);
    assert.ok(kids.indexOf(actionCard(s, 0)) < kids.indexOf(fdMain(s).querySelector(".ss-fd__adder")));
    assert.equal(fd(s, "add-action").getAttribute("aria-expanded"), "false");
    fd(s, "add-action").click();
    await settle();
    assert.ok(fdMain(s).querySelector(".ss-fd__targets"));
    assert.equal(fd(s, "add-action").textContent, "− Hide the actions to add");
    fd(s, "add-action").click();
    await settle();
    assert.equal(s.doc.activeElement, fd(s, "add-action"), "closing keeps focus on the toggle");
    s.E.closeFeedDialog();
    // a recipe opens with its own actions
    const recipe = { label: "Pop on follow", feed: { source: { kind: "event", events: ["next_alert"] }, actions: [{ target: "flash_class", options: { class_name: "sporePop" } }] } };
    s.E.openFeedDialog(t, null, { recipe });
    assert.deepEqual(plain(s.E.feedDialog.work.actions.map((a) => a.target)), ["flash_class"]);
    s.E.closeFeedDialog();
    // a block's starting rule (made when the block is added) is unchanged
    const c = await s.add("subathon_timer");
    assert.ok(c.data_feed[0].actions.length > 0);
});

/* ------------------------------------------------------------------ option controls */

test("Play an animation: Shake / Pop / Other (type its name); a stored custom name shows as Other", async () => {
    const s = await boot();
    const t = await s.add("text");
    t.data_feed = [s.E.normalizeFeed({ id: "r1", source: { kind: "event", events: ["new-message"] },
        actions: [{ target: "flash_class", options: { class_name: "sporeShake" } }] })];
    s.E.openFeedDialog(t, "r1", { step: "action" });
    const w = s.E.feedDialog.work;
    const sel = () => opt(s, 0, "class_name").querySelector("select");
    const box = () => opt(s, 0, "class_name").querySelector("[data-other-text]");
    assert.deepEqual(sel().querySelectorAll("option").map((o) => o.textContent), ["Shake", "Pop", "Other (type its name)"]);
    assert.equal(sel().value, "sporeShake");
    assert.equal(box().hidden, true);
    setValue(s.win, sel(), "__other__", ["change"]);
    assert.equal(box().hidden, false);
    assert.equal(s.doc.activeElement, box(), "the name box gets focus");
    // VRUNTIME-3: no name yet means no animation (not the Shake picked before), and it says so.
    assert.equal(w.actions[0].options.class_name, "", "Other with no name keeps no earlier animation");
    assert.ok(fdTrace(s).some((l) => /no animation name yet/.test(l)), fdTrace(s).join(" | "));
    assert.ok(!fdTrace(s).some((l) => /Shake/.test(l)), fdTrace(s).join(" | "));
    assert.match(s.$('.ss-fd__step[data-step="action"]').textContent, /⚠/);
    s.E.renderFeedDialog();
    assert.equal(sel().value, "__other__", "a redraw keeps Other with its empty box");
    assert.equal(box().hidden, false);
    setValue(s.win, box(), "  wiggle ", ["change"]);
    assert.equal(w.actions[0].options.class_name, "wiggle");
    assert.equal(box().value, "wiggle");
    assert.match(opt(s, 0, "class_name").querySelector("[data-other-note]").textContent, /isn't in this template's Custom code/);
    assert.ok(fdTrace(s).some((l) => /Play the wiggle animation/.test(l)), fdTrace(s).join(" | "));
    // a name found in the template's own code is fine
    s.E.state.model.advanced_js = "document.head.insertAdjacentHTML('beforeend', '<style>.wiggle{}</style>')";
    s.E.renderFeedDialog();
    assert.equal(sel().value, "__other__");
    assert.equal(box().value, "wiggle");
    assert.equal(opt(s, 0, "class_name").querySelector("[data-other-note]").hidden, true);
    setValue(s.win, sel(), "sporePop", ["change"]);
    assert.equal(w.actions[0].options.class_name, "sporePop");
    assert.equal(box().hidden, true);
    // the card names the animation (L5)
    assert.equal(s.E.feedActionText(t, w.actions[0], 0), "Play the Pop animation");
    // any catalog shape: choices + an "Other" marker, an `other` label, or plain strings
    const marked = s.E.feedOptionControl({ key: "fx", type: "select", default: "a",
        options: [{ id: "a", label: "A" }, { id: "__other__", label: "Something else…" }] }, "zz", () => {});
    assert.deepEqual(marked.querySelectorAll("option").map((o) => o.textContent), ["A", "Something else…"]);
    assert.equal(marked.querySelector("[data-other-text]").value, "zz");
    const labelled = s.E.feedOptionControl({ key: "class_name", type: "select", default: "sporePop",
        options: [{ value: "sporePop", label: "Pop" }], other: "Your own" }, undefined, () => {});
    assert.deepEqual(labelled.querySelectorAll("option").map((o) => o.textContent), ["Pop", "Your own"]);
    const plainSel = s.E.feedOptionControl({ key: "mode", type: "select", options: ["x", "y"] }, "y", () => {});
    assert.equal(plainSel.tagName, "SELECT", "no Other for an ordinary select");
});

test("numbers: a clamped value is written back (Show for 0 → 0.1), (ms) options read in seconds, live while typing", async () => {
    const s = await boot();
    const t = await s.add("text");
    t.data_feed = [s.E.normalizeFeed({ id: "r1", source: { kind: "event", events: ["new-message"] },
        actions: [{ target: "show_for", options: { seconds: 5 } }, { target: "flash_class", options: { duration_ms: 420 } }] })];
    s.E.openFeedDialog(t, "r1", { step: "action" });
    const w = s.E.feedDialog.work;
    const secs = opt(s, 0, "seconds");
    setValue(s.win, secs, "0", ["change"]);
    assert.equal(w.actions[0].options.seconds, 0.1);
    assert.equal(secs.value, "0.1", "W10: the box shows what is kept");
    setValue(s.win, secs, "9999", ["change"]);
    assert.equal(secs.value, "600");
    // typed (not yet left): What happens follows
    setValue(s.win, secs, "7", ["input"]);
    assert.ok(fdTrace(s).some((l) => /Show for 7 s/.test(l)), fdTrace(s).join(" | "));
    const dur = opt(s, 1, "duration_ms");
    assert.equal(dur.value, "0.42");
    assert.equal(dur.closest(".ss-form-row").querySelector("label").textContent, "How long (seconds)");
    setValue(s.win, dur, "1.5", ["change"]);
    assert.equal(w.actions[1].options.duration_ms, 1500, "stored in ms");
    setValue(s.win, dur, "", ["change"]);
    assert.equal("duration_ms" in w.actions[1].options, false);
    assert.equal(s.E.feedOptionLabel({ key: "fade_in_ms", type: "number", label: "Fade in (ms)" }), "Fade in (seconds)");
    assert.equal(s.E.feedOptionTip({ key: "fade_in_ms", type: "number", tooltip: "How long it fades (1000 = 1 second)." }), "How long it fades.");
    // Start after / Wait before acting follow typing too
    setValue(s.win, actionCard(s, 1).querySelector('[data-fd="delay"]'), "2", ["input"]);
    assert.equal(w.actions[1].delay_ms, 2000);
    assert.ok(fdTrace(s).some((l) => /^At 2 s: /.test(l)), fdTrace(s).join(" | "));
});

test("Add a row: one Row text control (the Value step's text, its own, or the list's template); No text only for Set the text", async () => {
    const s = await boot();
    const l = await s.add("list");
    l.data_feed = [s.E.normalizeFeed({ id: "r1", source: { kind: "event", events: ["new-message"] }, value: { text: "{username}" },
        actions: [{ target: "list_add", options: {} }] })];
    s.E.openFeedDialog(l, "r1", { step: "action" });
    const w = s.E.feedDialog.work;
    const mode = () => actionCard(s, 0).querySelector('[data-fd="text-mode"]');
    assert.equal(opt(s, 0, "row_from"), null, "no second control for the same thing");
    assert.equal(opt(s, 0, "fallback"), null, "the nameless-event name only matters with the list's template");
    assert.equal(mode().closest(".ss-form-row").querySelector("label").textContent, "Row text");
    assert.deepEqual(mode().querySelectorAll("option").map((o) => o.textContent),
        ["Use the Value step's text", "Its own text", "The list's row template"]);
    setValue(s.win, mode(), "from:list", ["change"]);
    await settle();
    assert.equal(w.actions[0].options.row_from, "list");
    assert.ok(opt(s, 0, "fallback"), "now the fallback name shows");
    assert.ok(fdTrace(s).includes("At 0 s: Add a row from the list's row template"), fdTrace(s).join(" | "));
    assert.equal(s.E.feedActionText(l, w.actions[0], 0), "Add a row (the list's row template)");
    setValue(s.win, mode(), "own", ["change"]);
    await settle();
    assert.equal("row_from" in w.actions[0].options, false);
    assert.equal(w.actions[0].text, "{username}");
    s.E.closeFeedDialog();
    // Set the text can clear it; an older blank text stays selectable where it was set
    const t = await s.add("text");
    t.data_feed = [s.E.normalizeFeed({ id: "r1", source: { kind: "event", events: ["new-message"] }, actions: [{ target: "set_text", options: {} }] })];
    s.E.openFeedDialog(t, "r1", { step: "action" });
    assert.ok(mode().querySelectorAll("option").some((o) => o.value === "blank"));
    s.E.closeFeedDialog();
    const img = await s.add("image");
    img.data_feed = [s.E.normalizeFeed({ id: "r1", source: { kind: "event", events: ["new-message"] }, actions: [{ target: "set_src", options: {} }] })];
    s.E.openFeedDialog(img, "r1", { step: "action" });
    assert.ok(!mode().querySelectorAll("option").some((o) => o.value === "blank"), "clearing a picture makes no sense");
    // an image with no address does nothing, and says so
    s.E.feedDialog.work.value.text = "";
    s.E.renderFeedDialog();
    setValue(s.win, fd(s, "sample"), "{}", ["input"]);
    assert.ok(fdTrace(s).some((l) => /Set the image: no file or address yet, so nothing changes/.test(l)), fdTrace(s).join(" | "));
    s.E.feedDialog.work.value.text = "pic.png";
    s.E.renderFeedDialog();
    assert.ok(fdTrace(s).some((l) => /Change the picture to pic\.png/.test(l)), fdTrace(s).join(" | "));
});

test("amount kind: leaving a random range or a live value drops its keys (W21)", async () => {
    const s = await boot();
    const counter = await s.add("counter");
    const t = await s.add("text");
    t.data_feed = [s.E.normalizeFeed({ id: "r1", source: { kind: "event", events: ["new-message"] },
        actions: [{ target: "counter_adjust", options: { counter_id: counter.counter.counter_id } }] })];
    s.E.openFeedDialog(t, "r1", { step: "action" });
    const a = s.E.feedDialog.work.actions[0];
    const amount = () => actionCard(s, 0).querySelector('[data-fd="amount"]');
    setValue(s.win, amount(), "random_float", ["change"]);
    await settle();
    assert.deepEqual([a.min, a.max, a.decimals], [1, 5, 2]);
    setValue(s.win, amount(), "random_int", ["change"]);
    await settle();
    assert.equal("decimals" in a, false);
    setValue(s.win, amount(), "source", ["change"]);
    await settle();
    assert.deepEqual(["min" in a, "max" in a, a.fallback], [false, false, 0]);
    setValue(s.win, actionCard(s, 0).querySelector('[data-fd="source"]'), "stats", ["change"]);
    await settle();
    setValue(s.win, amount(), "fixed", ["change"]);
    await settle();
    assert.deepEqual(["source" in a, "source_id" in a, "fallback" in a], [false, false, false]);
    assert.deepEqual(Object.keys(plain(a)).sort(), ["amount", "fixed", "options", "target", "unit", "when"]);
});

test("moving actions with nothing to change are flagged; words for waits, times and exits", async () => {
    const s = await boot();
    const t = await s.add("text");
    const P = (a) => s.E.feedActionProblems(t, a);
    assert.match(P({ target: "transform_jitter", options: { rotate_range: 0, translate_range: 0 } }).join(" "), /has nothing to change yet/);
    assert.deepEqual(plain(P({ target: "transform_jitter", options: { rotate_range: 8 } })), []);
    assert.deepEqual(plain(P({ target: "transform_jitter", options: { scale_min: 0.9, scale_max: 1.1 } })), []);
    assert.match(P({ target: "set_transform", options: {} }).join(" "), /fill in at least one field/);
    assert.deepEqual(plain(P({ target: "set_transform", options: { rotate_deg: 0 } })), []);
    assert.equal(s.E.feedSecondsText(10800000), "3 h");
    assert.equal(s.E.feedSecondsText(5430000), "1 h 30 min 30 s");
    assert.equal(s.E.feedSecondsText(90000), "1 min 30 s");
    assert.equal(s.E.feedDurationText(-120), "−2 min");
    const timer = { type: "timer" };
    const set = s.E.findFeedTarget("timer", "timer_set");
    assert.equal(s.E.feedDescribeAction(set, { options: {} }, 10800, { text: "" }, set.label), "Set the timer to 3 h");
    assert.equal(s.E.feedActionText(timer, { target: "show_for", options: { seconds: 2, anim_in: "none", anim_out: "none" } }, 0),
        "Show for 2 s (no entrance animation, no exit animation)");
    const tt = s.E.findFeedTarget("text", "set_text");
    assert.equal(s.E.feedDescribeAction(tt, { options: {} }, "", { text: "Hi" }, tt.label), "Write “Hi”");
});

/* ------------------------------------------------------------------ Send to preview, card ▶ */

test("Send to preview runs the window's draft, even a new unsaved rule; closing puts the saved template back", async () => {
    const s = await boot();
    const t = await s.add("text");
    readyPreview(s);
    s.E.openFeedDialog(t, null, { step: "action" });
    const w = s.E.feedDialog.work;
    w.source.events = ["new-message"];
    w.enabled = false;
    w.actions = [s.E.normalizeFeedAction({ target: "set_text", options: {}, text: "DRAFT {username}" })];
    s.E.renderFeedDialog();
    assert.equal(s.$("#ss-preview-dialog").hasAttribute("hidden"), true);
    assert.equal(fd(s, "send").disabled, false, "Preview closed is fine: Send opens it");
    fd(s, "send").click();
    assert.equal(s.$("#ss-preview-dialog").hasAttribute("hidden"), false, "Preview opened");
    assert.ok(s.$("#ss-preview-dialog").classList.contains("is-above-modal"), "above the rule window");
    await run(s);
    const drafts = posts(s, "/preview/draft");
    const el = drafts.at(-1).model.elements.find((e) => e.id === t.id);
    assert.equal(el.data_feed.length, 1, "the new rule is in Preview's draft");
    assert.equal(el.data_feed[0].actions[0].text, "DRAFT {username}");
    assert.equal(el.data_feed[0].enabled, true, "an off rule runs for the test");
    assert.equal(t.data_feed.length, 0, "the block itself is untouched");
    const emit = posts(s, "/preview/emit").at(-1);
    assert.equal(emit.event, "new-message");
    assert.equal(emit.data.username, JSON.parse(fd(s, "sample").value).username);
    assert.match(fd(s, "send-status").textContent, /^Sent to Preview at \d+:\d\d\. The rule is off, but Preview runs it/);
    // the same draft again: no reload, just the event
    const before = posts(s, "/preview/draft").length;
    fd(s, "send").click();
    await run(s);
    assert.equal(posts(s, "/preview/draft").length, before);
    assert.equal(posts(s, "/preview/emit").length, 2);
    // Cancel: Preview drops back to its layer and gets the saved template (no rule) again
    s.E.closeFeedDialog();
    assert.equal(s.$("#ss-preview-dialog").classList.contains("is-above-modal"), false);
    await run(s);
    const last = posts(s, "/preview/draft").at(-1).model.elements.find((e) => e.id === t.id);
    assert.deepEqual(plain(last.data_feed || []), []);
});

test("what Send to preview fires per source, and why it can't", async () => {
    const s = await boot({ streamdeck_options: { description: "", actions: { party: { name: "Party", event: "zz_party", default_data: {} } } } });
    const t = await s.add("text");
    const N = (src) => s.E.normalizeFeed({ id: "r9", source: src, actions: [] });
    assert.deepEqual(plain(s.E.feedPreviewEmit(t, N({ kind: "streamdeck", streamdeck_action: "party" }), { a: 1 })), { event: "zz_party", data: { a: 1 } });
    assert.match(s.E.feedPreviewEmit(t, N({ kind: "streamdeck", streamdeck_action: "" }), {}).why, /Pick a Stream Deck key/);
    assert.deepEqual(plain(s.E.feedPreviewEmit(t, N({ kind: "twitch_api", twitch_api: { endpoint: "https://api.twitch.tv/helix/users" } }), { requestId: "x" })),
        { event: "twitch-api-response", data: { requestId: "x" } });
    assert.match(s.E.feedPreviewEmit(t, N({ kind: "twitch_api" }), {}).why, /Twitch API address/);
    assert.deepEqual(plain(s.E.feedPreviewEmit(t, N({ kind: "template_output", template_output: { template: "w", event: "wheel_result", match: {} } }), { label: "A" })),
        { event: "template_output", data: { template: "w", event: "wheel_result", data: { label: "A" } } });
    assert.match(s.E.feedPreviewEmit(t, N({ kind: "value", value: { kind: "data_source", source: "stats" } }), {}).why, /updates by itself/);
    assert.match(s.E.feedPreviewEmit(t, N({ kind: "event", events: [] }), {}).why, /Pick an event/);
});

test("card ▶ opens the rule on its test and plays it in Preview", async () => {
    const s = await boot();
    const t = await s.add("text");
    t.data_feed = [s.E.normalizeFeed({ id: "r1", label: "Hi", source: { kind: "event", events: ["new-message"] },
        actions: [{ target: "show" }] })];
    s.E.pushHistory();
    s.select(t.id);
    readyPreview(s);
    const card = s.$('#ss-bindings-host .ss-feed[data-feed-id="r1"]');
    const play = card.querySelectorAll(".ss-feed__icon").find((b) => b.getAttribute("data-feed-btn") === "test");
    assert.match(play.getAttribute("data-ss-tip") || play.title, /plays a test event in Preview/);
    play.click();
    assert.ok(dlg(s));
    assert.equal(dlg(s).querySelector(".ss-fd__step.is-current").getAttribute("data-step"), "action");
    await run(s);
    const emit = posts(s, "/preview/emit").at(-1);
    assert.equal(emit && emit.event, "new-message");
    assert.match(fd(s, "send-status").textContent, /^Sent to Preview/);
    // a saved, unchanged, switched-on rule: Preview's draft is the template as saved
    const el = posts(s, "/preview/draft").at(-1).model.elements.find((e) => e.id === t.id);
    assert.deepEqual(plain(el.data_feed.map((f) => f.id)), ["r1"]);
});

/* The runtime round's catalog fields: `other` on the animation, show_when, text_when,
   blank_text and describe_when (mirrored here on top of the fixture's catalog). */
function newCatalog() {
    const cat = JSON.parse(JSON.stringify(API.data_catalog));
    for (const rows of Object.values(cat.targets)) {
        for (const t of rows) {
            if (t.id === "flash_class") {
                const o = t.options.find((x) => x.key === "class_name");
                Object.assign(o, { type: "select", default: "sporeShake", other: "Other (type its name)",
                    options: [{ id: "sporeShake", label: "Shake" }, { id: "sporePop", label: "Pop" }] });
            }
            if (t.id === "list_add") {
                t.text_when = { row_from: ["value"] };
                t.describe_when = { row_from: { list: "Add a row from the list's row template" } };
                t.options.find((x) => x.key === "fallback").show_when = { row_from: ["list"] };
            }
            if (t.id === "set_text") { t.blank_text = true; }
        }
    }
    return cat;
}

test("new catalog fields: other, show_when, text_when, blank_text, describe_when; a new rule has no name", async () => {
    const s = await bootEditor({ template: "zz", models: { zz: blankModel("zz") }, routes: [["/api/spore-studio/data-catalog", newCatalog()]] });
    const l = await s.add("list");
    l.data_feed = [s.E.normalizeFeed({ id: "r1", source: { kind: "event", events: ["new-message"] }, actions: [{ target: "list_add", options: {} }] })];
    s.E.openFeedDialog(l, "r1", { step: "action" });
    const w = s.E.feedDialog.work;
    const mode = () => actionCard(s, 0).querySelector('[data-fd="text-mode"]');
    assert.deepEqual(mode().querySelectorAll("option").map((o) => o.textContent), ["Use the Value step's text", "Its own text", "The list's row template"]);
    assert.equal(opt(s, 0, "fallback"), null);
    setValue(s.win, mode(), "from:list", ["change"]);
    await settle();
    assert.equal(w.actions[0].options.row_from, "list");
    assert.ok(opt(s, 0, "fallback"), "show_when: the fallback shows with the list's template");
    assert.ok(fdTrace(s).includes("At 0 s: Add a row from the list's row template"), fdTrace(s).join(" | "));
    setValue(s.win, mode(), "value", ["change"]);
    await settle();
    assert.equal(opt(s, 0, "fallback"), null);
    s.E.closeFeedDialog();
    // the animation's `other`
    const t = await s.add("text");
    t.data_feed = [s.E.normalizeFeed({ id: "r1", source: { kind: "event", events: ["new-message"] },
        actions: [{ target: "flash_class", options: { class_name: "myWiggle" } }, { target: "set_text", options: {} }] })];
    s.E.openFeedDialog(t, "r1", { step: "action" });
    const sel = opt(s, 0, "class_name").querySelector("select");
    assert.deepEqual(sel.querySelectorAll("option").map((o) => o.textContent), ["Shake", "Pop", "Other (type its name)"]);
    assert.equal(sel.value, "__other__");
    assert.equal(opt(s, 0, "class_name").querySelector("[data-other-text]").value, "myWiggle");
    // typing updates What happens before the box is left
    setValue(s.win, opt(s, 0, "class_name").querySelector("[data-other-text]"), "zoomy", ["input"]);
    assert.ok(fdTrace(s).some((x) => /Play the zoomy animation/.test(x)), fdTrace(s).join(" | "));
    assert.ok(actionCard(s, 1).querySelector('[data-fd="text-mode"]').querySelectorAll("option").some((o) => o.value === "blank"), "blank_text");
    s.E.closeFeedDialog();
    // + New rule: no name taken from the block's starting rule
    const poll = await s.add("poll");
    s.E.openFeedDialog(poll, null);
    assert.equal(s.E.feedDialog.work.label, "");
    assert.equal(fd(s, "name").value, "");
});
