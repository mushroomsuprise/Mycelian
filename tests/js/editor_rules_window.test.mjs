// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// The Rule window (editor.js openFeedDialog and its step builders): what the merge of Rules and
// Live data added. Stream Deck key and Twitch API sources, the Value step's "no value needed" state,
// per-action Start after / Text / counter_adjust / Show-for animations, the 16-action cap, test
// samples per source and the "What happens" start times, and the wording inside the window.
//
// The new catalog targets (randomize_position, set_transform, transform_jitter, counter_adjust,
// show_for anim_in/anim_out, play_media fade_in_ms) come from the engine; here they are added to the
// fixture's data catalog through a route, in the shape the SPEC gives.

import test from "node:test";
import assert from "node:assert/strict";
import { plain, settle } from "./helpers/env.mjs";
import { API, bootEditor, blankModel, control, buttonByText, setValue } from "./helpers/editor_env.mjs";

const ANIM_IN = ["motion", "none", "fade", "slideIn", "scaleIn", "bounce", "typewriter", "flip", "zoom", "spring", "blur"];
const ANIM_OUT = ["motion", "none", "fade", "slideOut", "scaleOut", "bounce", "typewriter", "flip", "zoom", "spring", "blur"];
const opt = (key, label, type, dflt, extra = {}) => Object.assign({ key, label, type, default: dflt, tooltip: "" }, extra);
const NEW_TARGETS = [
    { id: "randomize_position", label: "Jump to a random spot", accepts: "trigger", amount: null, units: [], describe: "", description: "",
        options: [opt("x_min", "Left at least", "number", 0), opt("x_max", "Left at most", "number", -1), opt("y_min", "Top at least", "number", 0), opt("y_max", "Top at most", "number", -1)] },
    { id: "set_transform", label: "Move, turn or resize", accepts: "trigger", amount: null, units: [], describe: "", description: "",
        options: [opt("translate_x", "Move right", "number", ""), opt("translate_y", "Move down", "number", ""), opt("rotate_deg", "Turn", "number", ""), opt("scale", "Size", "number", "")] },
    { id: "transform_jitter", label: "Wiggle at random", accepts: "trigger", amount: null, units: [], describe: "", description: "",
        options: [opt("rotate_range", "Turn up to", "number", 0), opt("translate_range", "Move up to", "number", 0), opt("scale_min", "Size from", "number", ""), opt("scale_max", "Size to", "number", "")] },
    { id: "counter_adjust", label: "Change a counter", accepts: "item", amount: "number", units: [], describe: "", description: "",
        options: [opt("counter_id", "Counter", "select", "", { options: [] }), opt("operation", "What to do", "select", "increment", { options: ["increment", "decrement", "set", "reset"] })] },
];

function catalog() {
    const cat = JSON.parse(JSON.stringify(API.data_catalog));
    for (const rows of Object.values(cat.targets)) {
        for (const t of rows) {
            if (t.id === "show_for" && !t.options.some((o) => o.key === "anim_in")) {
                t.options.push(opt("anim_in", "Entrance", "select", "motion", { options: ANIM_IN }), opt("anim_out", "Exit", "select", "motion", { options: ANIM_OUT }));
            }
            if (t.id === "play_media" && !t.options.some((o) => o.key === "fade_in_ms")) { t.options.push(opt("fade_in_ms", "Fade in (ms)", "number", "")); }
        }
        const have = new Set(rows.map((t) => t.id));
        for (const nt of NEW_TARGETS) { if (!have.has(nt.id)) { rows.push(JSON.parse(JSON.stringify(nt))); } }
    }
    return cat;
}

const KEYS = {
    party: { name: "Party time", description: "", event: "zz_party", default_data: { seconds: 4 } },
    reset: { name: "Reset count", description: "Puts it back", event: "zz_reset", default_data: { amount: 1, who: "mod" } },
};

async function boot(extra = {}) {
    return bootEditor({ template: "zz", models: { zz: blankModel("zz", extra) }, routes: [["/api/spore-studio/data-catalog", catalog()]] });
}
async function withKeys(keys = KEYS) {
    return boot({ streamdeck_options: { description: "", actions: JSON.parse(JSON.stringify(keys)) } });
}

const dlg = (s) => s.doc.querySelector(".ss-fd");
const fd = (s, name) => dlg(s).querySelector('[data-fd="' + name + '"]');
const fdMain = (s) => dlg(s).querySelector(".ss-fd__main");
const fdTrace = (s) => fd(s, "trace").querySelectorAll("li").map((li) => li.className.replace("ss-fd__trace-", "") + ":" + li.textContent);
const tab = (s, id) => dlg(s).querySelector('.ss-fd__tab[data-tab="' + id + '"]');
const actionCard = (s, i) => fdMain(s).querySelector('.ss-fd__action[data-action-index="' + i + '"]');
const step = (s, id) => dlg(s).querySelector('.ss-fd__step[data-step="' + id + '"]');

/* ------------------------------------------------------------------ model */

test("normalizeFeed keeps the merged rule keys: new sources, per-action wait, text and amount kinds", async () => {
    const { E } = await boot();
    const sd = E.normalizeFeed({ source: { kind: "streamdeck", streamdeck_action: 7 }, actions: [] });
    assert.deepEqual([sd.source.kind, sd.source.streamdeck_action], ["streamdeck", "7"]);
    const tw = E.normalizeFeed({ source: { kind: "twitch_api", twitch_api: { endpoint: "https://api.twitch.tv/helix/users", method: "post" } } });
    assert.deepEqual(plain(tw.source.twitch_api), { endpoint: "https://api.twitch.tv/helix/users", method: "POST", params_json: "", body_json: "" });
    assert.equal(E.normalizeFeed({ source: { kind: "twitch_api", twitch_api: { method: "FETCH" } } }).source.twitch_api.method, "GET");
    assert.equal(E.normalizeFeed({ source: { kind: "nope" } }).source.kind, "event");
    // an event rule gets no Stream Deck or Twitch keys it never had
    const ev = E.normalizeFeed({ source: { kind: "event", events: ["x"] } });
    assert.equal("streamdeck_action" in ev.source, false);
    assert.equal("twitch_api" in ev.source, false);
    const f = E.normalizeFeed({ actions: [
        { target: "show", delay_ms: "1500" },
        { target: "show", delay_ms: 9e9 },
        { target: "show", delay_ms: -5 },
        { target: "set_text", text: 12 },
        { target: "counter_adjust", amount: "random_float", min: "1", max: "x", decimals: "2" },
        { target: "counter_adjust", amount: "source", source: "stats", source_id: 3, fallback: "0" },
        { target: "counter_adjust", amount: "weird" },
        { target: "show" },
    ] });
    const a = f.actions;
    assert.deepEqual([a[0].delay_ms, a[1].delay_ms, a[2].delay_ms], [1500, 600000, 0]);
    assert.equal(a[3].text, "12");
    assert.deepEqual([a[4].amount, a[4].min, "max" in a[4], a[4].decimals], ["random_float", 1, false, 2]);
    assert.deepEqual([a[5].amount, a[5].source, a[5].source_id, a[5].fallback], ["source", "stats", "3", 0]);
    assert.equal(a[6].amount, "result");
    // optional keys stay absent until used, so older rules keep their shape
    assert.deepEqual(Object.keys(a[7]).sort(), ["amount", "fixed", "options", "target", "unit", "when"]);
});

/* ------------------------------------------------------------------ Stream Deck source */

test("Stream Deck key tab: picks a key no other rule uses, shows the key's data, and warns about a missing key", async () => {
    const s = await withKeys();
    const t = await s.add("text");
    t.data_feed = [s.E.normalizeFeed({ id: "feed1", source: { kind: "streamdeck", streamdeck_action: "party" }, actions: [{ target: "show" }] })];
    s.E.openFeedDialog(t, null);
    assert.deepEqual(dlg(s).querySelectorAll(".ss-fd__tab").map((b) => b.textContent),
        ["Events", "A live value", "Another template", "Stream Deck key", "Twitch API"]);
    tab(s, "streamdeck").click();
    await settle();
    const w = s.E.feedDialog.work;
    assert.equal(w.source.kind, "streamdeck");
    assert.equal(w.source.streamdeck_action, "reset", "party is taken by the other rule");
    assert.equal(tab(s, "streamdeck").getAttribute("aria-pressed"), "true");
    const cards = fdMain(s).querySelectorAll(".ss-fd__card[data-sdkey]");
    assert.deepEqual(cards.map((c) => c.querySelector("b").textContent), ["Party time", "Reset count"]);
    assert.deepEqual(plain(JSON.parse(fd(s, "sample").value)), { amount: 1, who: "mod" });
    assert.deepEqual(fdMain(s).querySelectorAll(".ss-fd__fields .ss-chip-btn").map((c) => c.textContent), ["amount", "who"]);
    assert.match(step(s, "source").textContent, /Stream Deck key “Reset count” ✓/);
    fdMain(s).querySelector('.ss-fd__card[data-sdkey="party"]').click();
    await settle();
    assert.equal(w.source.streamdeck_action, "party");
    assert.deepEqual(plain(JSON.parse(fd(s, "sample").value)), { seconds: 4 }, "the sample follows the key");
    // Send to preview presses the key in Preview (its event, with the sample as the press data)
    assert.equal(fd(s, "send").disabled, false);
    assert.equal(fd(s, "send-note").hidden, true);
    assert.deepEqual(plain(s.E.feedPreviewEmit(t, w, { seconds: 4 })), { event: "zz_party", data: { seconds: 4 } });
    assert.match(fdTrace(s)[0], /Source: Stream Deck key “Party time”/);
    // a key that was deleted from the template
    w.source.streamdeck_action = "gone";
    s.E.renderFeedDialog();
    // VList-5: the agreed sentence, without the key's internal id
    assert.match(fdMain(s).textContent, /Its Stream Deck key was removed — pick another key\./);
    assert.ok(!/“gone”/.test(fdMain(s).textContent), "no internal key id");
    assert.equal(fd(s, "send").disabled, true);
    assert.match(fd(s, "send-note").textContent, /Pick a Stream Deck key/);
    assert.match(step(s, "source").className, /is-problem/);
    assert.ok(s.E.feedLocalProblems(t, w).includes("Its Stream Deck key was removed — pick another key."));
    w.source.streamdeck_action = "";
    assert.ok(s.E.feedLocalProblems(t, w).includes("No Stream Deck key is chosen."));
    assert.equal(s.E.feedSourceSummary(w), "No Stream Deck key chosen");
});

test("Add a Stream Deck key… opens Template settings in place of the window, which comes back with the new key", async () => {
    const s = await boot();
    const t = await s.add("text");
    s.E.openFeedDialog(t, null);
    tab(s, "streamdeck").click();
    await settle();
    assert.match(fdMain(s).textContent, /This template has no Stream Deck keys yet/);
    assert.equal(s.E.feedDialog.work.source.streamdeck_action, "");
    fd(s, "sd-add").click();
    await settle();
    const overlay = s.doc.querySelector(".ss-create-overlay");
    assert.equal(overlay.hidden, true, "the rule window waits under the settings");
    assert.equal(s.win.SporeStudioShell.settingsOpen(), true);
    // a key is added there, then the settings close
    s.E.state.model.streamdeck_options.actions.boom = { name: "Boom", description: "", event: "zz_boom", default_data: {} };
    s.win.SporeStudioShell.closeSettings();
    await settle();
    assert.equal(overlay.hidden, false);
    assert.equal(s.E.feedDialog.work.source.streamdeck_action, "boom", "the new key is picked");
    assert.equal(s.doc.activeElement && s.doc.activeElement.getAttribute("data-sdkey"), "boom", "focus lands on it");
});

/* ------------------------------------------------------------------ Twitch API source */

test("Twitch API tab: request fields, checks on the address and JSON, a sample answer for this rule's request", async () => {
    const s = await boot();
    const t = await s.add("text");
    s.E.openFeedDialog(t, null);
    const w = s.E.feedDialog.work;
    tab(s, "twitch_api").click();
    await settle();
    assert.deepEqual(plain(w.source.twitch_api), { endpoint: "", method: "GET", params_json: "", body_json: "" });
    assert.match(fd(s, "tw-problems").textContent, /No Twitch API address is entered/);
    assert.match(step(s, "source").className, /is-problem/);
    setValue(s.win, fd(s, "tw-endpoint"), "http://example.com", ["input"]);
    assert.match(fd(s, "tw-problems").textContent, /must start with https:\/\/api\.twitch\.tv\//);
    setValue(s.win, fd(s, "tw-endpoint"), "https://api.twitch.tv/helix/users", ["input"]);
    setValue(s.win, fd(s, "tw-method"), "POST", ["change"]);
    setValue(s.win, fd(s, "tw-params_json"), "[1]", ["input"]);
    assert.match(fd(s, "tw-problems").textContent, /Parameters must be written like \{"login": "name"\}/);
    setValue(s.win, fd(s, "tw-params_json"), '{"login":"x"}', ["input"]);
    setValue(s.win, fd(s, "tw-body_json"), '{"a":1}', ["change"]);
    assert.equal(fd(s, "tw-problems").hidden, true);
    assert.deepEqual(plain(w.source.twitch_api), { endpoint: "https://api.twitch.tv/helix/users", method: "POST", params_json: '{"login":"x"}', body_json: '{"a":1}' });
    assert.match(step(s, "source").textContent, /Twitch API POST \/helix\/users ✓/);
    const rid = "spore_tw_" + t.id.replace(/[^a-zA-Z0-9_]/g, "_") + "_" + w.id;
    assert.equal(s.E.feedTwitchRequestId(t, w), rid);
    // the request id is plumbing: only in the tooltip of the hint that says how to read the answer
    assert.doesNotMatch(fdMain(s).textContent, /Request id/);
    assert.equal(fd(s, "tw-answer-hint").title, "Request id: " + rid);
    const sample = JSON.parse(fd(s, "sample").value);
    assert.deepEqual([sample.success, sample.requestId], [true, rid]);
    assert.ok(fdTrace(s).includes("ok:Only Twitch's answer to this rule's request"));
    // an answer to another request stops the rule
    const other = s.E.runFeedTest(t, w, { success: true, requestId: "spore_tw_x_feed9" });
    assert.equal(other.at(-1).text, "Stops here: this answer is for another request.");
    // the Filter step checks the answer; there are no user names to filter
    s.E.feedDialogGo("filter");
    assert.equal(control(fdMain(s), "Only these users"), null);
    assert.ok(control(fdMain(s), "Worked"), "success has a quick true/false pick");
    buttonByText(fdMain(s), "+ Add a check").click();
    await settle();
    assert.equal(w.filters.rules.length, 1);
});

/* ------------------------------------------------------------------ Value step */

test("Value step: a rule whose actions need no value says the step can be skipped", async () => {
    const s = await boot();
    const t = await s.add("text");
    s.E.openFeedDialog(t, null, { step: "value" });
    const w = s.E.feedDialog.work;
    w.actions = [{ target: "show_for", options: {} }, { target: "flash_class", options: {} }];
    s.E.renderFeedDialog();
    assert.equal(fd(s, "value-skip").textContent.startsWith("None of this rule's actions use a value. You can skip this step."), true);
    assert.equal(fd(s, "formula"), null);
    assert.match(step(s, "value").textContent, /Not needed ✓/);
    assert.equal(s.E.feedValueSummary(w, t).main, "Not needed");
    fd(s, "value-anyway").click();
    await settle();
    assert.ok(fd(s, "formula"), "the formula is back");
    assert.equal(s.doc.activeElement, fd(s, "formula"));
    // a text action that writes its own text needs no value; one that uses {value} does
    w.actions = [{ target: "set_text", options: {}, text: "Hi {username}" }];
    assert.equal(s.E.feedNeedsValue(t, w), false);
    w.actions[0].text = "Total {value}";
    assert.equal(s.E.feedNeedsValue(t, w), true);
    w.actions = [{ target: "set_text", options: {} }];
    assert.equal(s.E.feedNeedsValue(t, w), true, "the Value step's text is used");
    w.actions = [{ target: "show", options: {} }];
    w.value.number = "{amount}";
    assert.equal(s.E.feedNeedsValue(t, w), true, "a formula that is set keeps the editors");
});

/* ------------------------------------------------------------------ Action step */

test("Action step: Start after, start times in What happens, and the card lines", async () => {
    const s = await boot();
    const t = await s.add("text");
    t.animations = Object.assign({}, t.animations, { anim_in: "fade", anim_out: "fade" });
    s.E.openFeedDialog(t, null, { step: "action" });
    const w = s.E.feedDialog.work;
    w.source.events = ["new-message"];
    w.timing.delay_ms = 250;
    w.actions = [{ target: "show_for", options: { seconds: 3, anim_in: "bounce" } }, { target: "flash_class", options: {} }];
    s.E.renderFeedDialog();
    assert.match(control(actionCard(s, 0), "Start after").closest(".ss-form-row").textContent, /counted from when the rule fires/);
    assert.match(control(actionCard(s, 1), "Start after").closest(".ss-form-row").textContent, /counted from when the previous action starts/);
    setValue(s.win, fd(s, "wait"), "0.5", ["change"]);
    assert.equal(w.timing.delay_ms, 500);
    setValue(s.win, actionCard(s, 1).querySelector('[data-fd="delay"]'), "1.25", ["change"]);
    assert.equal(w.actions[1].delay_ms, 1250);
    setValue(s.win, actionCard(s, 0).querySelector('[data-fd="delay"]'), "999", ["change"]);
    assert.equal(w.actions[0].delay_ms, 600000, "at most 10 minutes");
    assert.equal(actionCard(s, 0).querySelector('[data-fd="delay"]').value, "600");
    setValue(s.win, actionCard(s, 0).querySelector('[data-fd="delay"]'), "0", ["change"]);
    assert.equal("delay_ms" in w.actions[0], false, "0 leaves no key behind");
    const tr = fdTrace(s);
    assert.ok(tr.includes("info:Waits 0.5 s before the first action"), tr.join(" | "));
    assert.ok(tr.includes("act:At 0.5 s: Show for 3 s (enters with bounce, hides again at 3.5 s)"), tr.join(" | "));
    // the catalog's describe line names the animation: the default class in words
    assert.ok(tr.includes("act:At 1.75 s: Play the Pop animation"), tr.join(" | "));
    // Show for: entrance and exit, "Same as Motion tab" names the block's own animation
    const exit = actionCard(s, 0).querySelector('[data-opt="anim_out"]');
    assert.equal(exit.value, "motion");
    assert.equal(exit.querySelectorAll("option")[0].textContent, "Same as Motion tab (Fade)");
    setValue(s.win, exit, "none", ["change"]);
    assert.equal(w.actions[0].options.anim_out, "none");
    // the card's action lines say when each action starts
    // Each card line starts with a capital (V-usability-4).
    assert.equal(s.E.feedActionText(t, w.actions[1], 1), "Then after 1.25 s: Play the Pop animation");
    assert.equal(s.E.feedActionText(t, { target: "show", options: {}, delay_ms: 90000 }, 0), "After 1 min 30 s: Show this block");
    assert.equal(s.E.feedActionText(t, w.actions[0], 0), "Show for 3 s (enters with bounce, no exit animation)");
    assert.equal(s.E.feedActionText(t, { target: "set_transform", options: { rotate_deg: 15, scale: 1.2 } }, 0), "Move, turn or resize (turn 15°, size ×1.2)");
    assert.equal(s.E.feedActionText(t, { target: "transform_jitter", options: { rotate_range: 10, translate_range: 0 } }, 0), "Wiggle at random (turn ±10°)");
});

test("Action step: a text action uses the Value step's text or its own, with field chips", async () => {
    const s = await boot();
    const t = await s.add("text");
    s.E.openFeedDialog(t, null, { step: "action" });
    const w = s.E.feedDialog.work;
    w.source.events = ["new-message"];
    w.value.text = "{username}";
    w.actions = [{ target: "set_text", options: {} }];
    s.E.renderFeedDialog();
    const mode = () => actionCard(s, 0).querySelector('[data-fd="text-mode"]');
    assert.equal(mode().value, "value");
    assert.equal(actionCard(s, 0).querySelector('[data-fd="action-text"]'), null);
    setValue(s.win, mode(), "own", ["change"]);
    await settle();
    assert.equal(w.actions[0].text, "{username}", "starts from the Value step's text");
    const input = actionCard(s, 0).querySelector('[data-fd="action-text"]');
    assert.equal(s.doc.activeElement, input, "focus goes to the new text box");
    setValue(s.win, input, "Hi ", ["input", "change"]);
    input.setSelectionRange(3, 3);
    actionCard(s, 0).querySelectorAll(".ss-fd__fields .ss-chip-btn").find((c) => c.textContent === "Message text").click();
    assert.equal(w.actions[0].text, "Hi {message}");
    assert.match(actionCard(s, 0).textContent, /Looks like: Hi /);
    assert.ok(fdTrace(s).some((l) => /^act:At 0 s: .*“Hi /.test(l)), fdTrace(s).join(" | "));
    // The card says what it writes, with field names and no {keys}.
    assert.equal(s.E.feedActionText(t, w.actions[0], 0, w), "Write “Hi ‹Message text›”");
    setValue(s.win, mode(), "value", ["change"]);
    await settle();
    assert.equal("text" in w.actions[0], false);
});

test("Action step: Change a counter picks a counter, what to do, and the amount in five ways", async () => {
    const s = await boot();
    const counter = await s.add("counter");
    const cid = counter.counter.counter_id;
    const t = await s.add("text");
    s.E.openFeedDialog(t, null, { step: "action" });
    const w = s.E.feedDialog.work;
    w.source.events = ["new-message"];
    w.actions = [];
    s.E.renderFeedDialog();
    fdMain(s).querySelector('.ss-fd__card[data-target="counter_adjust"]').click();
    await settle();
    assert.equal(s.doc.activeElement, actionCard(s, 0).querySelector('[data-fd="target"]'), "focus lands on the new action");
    const c = () => actionCard(s, 0);
    assert.ok(s.E.feedLocalProblems(t, w).includes("“Change a counter” has no counter chosen."));
    assert.match(c().textContent, /has no counter chosen/);
    assert.deepEqual(c().querySelector('[data-fd="counter"]').querySelectorAll("option").map((o) => o.value), ["", cid]);
    setValue(s.win, c().querySelector('[data-fd="counter"]'), cid, ["change"]);
    assert.equal(w.actions[0].options.counter_id, cid);
    assert.deepEqual(c().querySelector('[data-fd="operation"]').querySelectorAll("option").map((o) => o.textContent),
        ["Add", "Take away", "Set to", "Reset to its start"]);
    assert.deepEqual(c().querySelector('[data-fd="amount"]').querySelectorAll("option").map((o) => o.value),
        ["result", "fixed", "random_int", "random_float", "source"]);
    // no generic rows for the two options it draws itself
    assert.equal(c().querySelector('[data-opt="counter_id"]'), null);
    setValue(s.win, c().querySelector('[data-fd="amount"]'), "random_float", ["change"]);
    await settle();
    assert.deepEqual([w.actions[0].min, w.actions[0].max, w.actions[0].decimals], [1, 5, 2]);
    setValue(s.win, c().querySelector('[data-fd="max"]'), "9", ["change"]);
    setValue(s.win, c().querySelector('[data-fd="decimals"]'), "12", ["change"]);
    assert.deepEqual([w.actions[0].max, w.actions[0].decimals], [9, 6]);
    // C2: the counter reads by the name its picker shows, never its id
    const cname = c().querySelector('[data-fd="counter"]').querySelectorAll("option")[1].textContent;
    assert.ok(fdTrace(s).includes("act:At 0 s: Add a random number from 1 to 9 to “" + cname + "”"), fdTrace(s).join(" | "));
    // C4: while this action brings its own amount, the Value step isn't needed and the formula
    // choice says so; with the formula in use it reads like the Value step
    assert.equal(s.E.feedNeedsValue(t, w), false);
    assert.equal(c().querySelector('[data-fd="amount"] option[value="result"]').textContent, "From the Value step (set it up there)");
    setValue(s.win, c().querySelector('[data-fd="amount"]'), "result", ["change"]);
    await settle();
    assert.equal(s.E.feedNeedsValue(t, w), true);
    assert.match(c().querySelector('[data-fd="amount"] option[value="result"]').textContent, /^The event's own number \(/);
    w.value.number = "{amount} * 2";
    s.E.renderFeedDialog();
    assert.match(c().querySelector('[data-fd="amount"] option[value="result"]').textContent, /^Value from the formula \(/);
    w.value.number = "";
    setValue(s.win, c().querySelector('[data-fd="amount"]'), "source", ["change"]);
    await settle();
    assert.ok(s.E.feedLocalProblems(t, w).includes("“Change a counter” has no live value chosen."));
    setValue(s.win, c().querySelector('[data-fd="source"]'), "stats", ["change"]);
    await settle();
    assert.ok(s.E.feedLocalProblems(t, w).includes("“Change a counter”: no total is picked for the live value."));
    setValue(s.win, c().querySelector('[data-fd="source-id"]'), "total_bits", ["change"]);
    assert.deepEqual([w.actions[0].source, w.actions[0].source_id, w.actions[0].fallback], ["stats", "total_bits", 0]);
    setValue(s.win, c().querySelector('[data-fd="operation"]'), "set", ["change"]);
    await settle();
    assert.match(s.E.feedActionText(t, w.actions[0], 0), new RegExp("^Set “" + cname + "” to this stream.s total bits$"));
    setValue(s.win, c().querySelector('[data-fd="amount"]'), "fixed", ["change"]);
    await settle();
    setValue(s.win, c().querySelector('[data-fd="fixed"]'), "7", ["change"]);
    assert.ok(fdTrace(s).includes("act:At 0 s: Set “" + cname + "” to 7"), fdTrace(s).join(" | "));
    setValue(s.win, c().querySelector('[data-fd="operation"]'), "reset", ["change"]);
    await settle();
    assert.equal(c().querySelector('[data-fd="amount"]'), null, "a reset needs no amount");
    assert.equal(s.E.feedActionText(t, w.actions[0], 0), "Reset “" + cname + "” to its start");
    assert.equal(s.E.feedNeedsValue(t, w), false);
    // a counter that is gone
    w.actions[0].options.counter_id = "nope";
    assert.ok(s.E.feedLocalProblems(t, w).includes("The counter “nope” isn't in this template."));
});

test("Action step: up to 16 actions; focus follows add, move and remove", async () => {
    const s = await boot();
    const t = await s.add("text");
    s.E.openFeedDialog(t, null, { step: "action" });
    const w = s.E.feedDialog.work;
    w.source.events = ["new-message"];
    w.actions = [];
    s.E.renderFeedDialog();
    for (let i = 0; i < 3; i += 1) {
        // once the rule has an action, the actions to add fold behind "+ Add an action"
        if (i > 0) {
            assert.equal(fdMain(s).querySelector(".ss-fd__targets"), null);
            fd(s, "add-action").click();
            await settle();
            assert.equal(fd(s, "add-action").getAttribute("aria-expanded"), "true");
            assert.equal(s.doc.activeElement, fdMain(s).querySelector(".ss-fd__targets .ss-fd__card"), "focus goes to the first action to add");
        }
        fdMain(s).querySelector('.ss-fd__card[data-target="show"]').click();
        await settle();
    }
    w.actions[1].target = "hide";
    s.E.renderFeedDialog();
    assert.equal(actionCard(s, 0).querySelector('[data-fd="up"]').disabled, true);
    assert.equal(actionCard(s, 2).querySelector('[data-fd="down"]').disabled, true);
    actionCard(s, 1).querySelector('[data-fd="up"]').click();
    await settle();
    assert.deepEqual(w.actions.map((a) => a.target), ["hide", "show", "show"]);
    // at the top now: focus moves to its Move down
    assert.equal(s.doc.activeElement, actionCard(s, 0).querySelector('[data-fd="down"]'));
    actionCard(s, 0).querySelector('[data-fd="down"]').click();
    await settle();
    assert.equal(s.doc.activeElement, actionCard(s, 1).querySelector('[data-fd="down"]'));
    actionCard(s, 1).querySelector('[data-fd="remove"]').click();
    await settle();
    assert.equal(w.actions.length, 2);
    assert.equal(s.doc.activeElement, actionCard(s, 1).querySelector('[data-fd="remove"]'), "the action that took its place");
    actionCard(s, 1).querySelector('[data-fd="remove"]').click();
    await settle();
    assert.equal(s.doc.activeElement, actionCard(s, 0).querySelector('[data-fd="remove"]'), "else the one before");
    actionCard(s, 0).querySelector('[data-fd="remove"]').click();
    await settle();
    assert.equal(s.doc.activeElement, fdMain(s).querySelector(".ss-fd__targets .ss-fd__card"), "else the action list");
    // the cap
    w.actions = Array.from({ length: 16 }, () => ({ target: "show", options: {} }));
    s.E.renderFeedDialog();
    assert.match(fd(s, "cap").textContent, /A rule can have up to 16 actions/);
    assert.equal(fd(s, "add-action").disabled, true);
    s.E.feedDialog.addOpen = true;
    s.E.renderFeedDialog();
    assert.ok(fdMain(s).querySelectorAll(".ss-fd__targets .ss-fd__card").every((b) => b.disabled));
    assert.match(step(s, "action").textContent, /✓/);
    w.actions.push({ target: "show", options: {} });
    assert.ok(s.E.feedLocalProblems(t, w).includes("A rule can have up to 16 actions."));
    s.E.renderFeedDialog();
    assert.match(step(s, "action").className, /is-problem/);
});

/* ------------------------------------------------------------------ wording, confirm, save */

test("the window says Rule: title, name, buttons, checks, confirms; Keep editing puts focus back", async () => {
    const s = await boot();
    const t = await s.add("text");
    t.data_feed = [s.E.newFeedFor(t, { label: "One" })];
    s.E.pushHistory();
    s.select(t.id);
    s.E.openFeedDialog(t, t.data_feed[0].id, { step: "filter" });
    assert.equal(dlg(s).querySelector(".ss-modal__title").textContent, "Rule");
    assert.match(fd(s, "name").placeholder, /^Name this rule/);
    assert.equal(fd(s, "save").textContent, "Save rule");
    assert.equal(fd(s, "delete").textContent, "Delete rule");
    const w = s.E.feedDialog.work;
    buttonByText(fdMain(s), "+ Add a check").click();
    buttonByText(fdMain(s), "+ Add a check").click();
    await settle();
    assert.deepEqual(control(fdMain(s), "Match").querySelectorAll("option").map((o) => o.textContent), ["All checks", "Any check"]);
    assert.ok(control(fdMain(s), "Checks"));
    assert.equal(fdMain(s).querySelector(".ss-feed__rule button").title, "Remove this check");
    assert.equal(w.filters.rules.length, 2);
    // dirty: Cancel asks; Keep editing returns focus to Cancel
    fd(s, "cancel").focus();
    fd(s, "cancel").click();
    await settle();
    let boxes = s.doc.querySelectorAll(".ss-create-overlay");
    let box = boxes[boxes.length - 1];
    assert.equal(box.querySelector(".ss-modal__title").textContent, "Discard changes to this rule?");
    buttonByText(box, "Keep editing").click();
    await settle();
    assert.ok(dlg(s));
    assert.equal(s.doc.activeElement, fd(s, "cancel"));
    // delete asks with "Delete rule"
    fd(s, "delete").click();
    boxes = s.doc.querySelectorAll(".ss-create-overlay");
    box = boxes[boxes.length - 1];
    assert.equal(box.querySelector(".ss-modal__title").textContent, "Delete “One”?");
    buttonByText(box, "Delete rule").click();
    await settle();
    assert.equal(dlg(s), null);
    assert.deepEqual(plain(s.E.elementByIdFromModel(t.id).data_feed), []);
});

test("a merged rule saves its new keys and round-trips through the saved template", async () => {
    const s = await withKeys();
    const t = await s.add("text");
    s.select(t.id);
    s.E.openFeedDialog(t, null);
    const w = s.E.feedDialog.work;
    tab(s, "streamdeck").click();
    await settle();
    w.label = "Party";
    w.actions = [{ target: "show_for", options: { seconds: 2, anim_in: "zoom" } },
        { target: "set_text", options: {}, text: "Go {who}!", delay_ms: 500 }];
    fd(s, "save").click();
    await settle();
    const saved = s.E.elementByIdFromModel(t.id).data_feed.find((f) => f.label === "Party");
    assert.equal(saved.source.streamdeck_action, "party");
    assert.deepEqual([saved.actions[1].text, saved.actions[1].delay_ms], ["Go {who}!", 500]);
    s.E.undo();
    assert.equal(s.E.elementByIdFromModel(t.id).data_feed.some((f) => f.label === "Party"), false, "one undo step");
    s.E.redo();
    await s.E.saveCurrent();
    await settle();
    const body = s.saved.at(-1);
    const model = body.model || body;
    const feed = model.elements.find((e) => e.id === t.id).data_feed.find((f) => f.label === "Party");
    assert.deepEqual(plain(feed.source), plain(saved.source));
    assert.deepEqual(plain(feed.actions), plain(saved.actions));
    // reopening shows the same thing: no change, so Cancel closes without asking
    s.E.openFeedDialog(s.E.elementByIdFromModel(t.id), feed.id);
    fd(s, "cancel").click();
    await settle();
    assert.equal(dlg(s), null);
});

/* ------------------------------------------------------------------ FIX3 polish */

test("C1: Change a counter's live value has the Source step's detail fields for every kind, and saves them", async () => {
    const s = await boot();
    const counter = await s.add("counter");
    const cid = counter.counter.counter_id;
    const t = await s.add("text");
    s.select(t.id);
    s.E.openFeedDialog(t, null, { step: "action" });
    const w = s.E.feedDialog.work;
    w.source.events = ["new-message"];
    w.label = "Live amount";
    w.actions = [{ target: "counter_adjust", options: { counter_id: cid, operation: "increment" }, amount: "source", source: "", fallback: 0 }];
    s.E.renderFeedDialog();
    const c = () => actionCard(s, 0);
    const labels = () => c().querySelectorAll(".ss-form-row__head label").map((l) => l.textContent);
    const pick = async (sid) => { setValue(s.win, c().querySelector('[data-fd="source"]'), sid, ["change"]); await settle(); };
    await pick("counter");
    assert.ok(labels().includes("Counter"), labels().join(","));
    assert.ok(c().querySelector('[data-fd="source-id"]'));
    await pick("stats");
    assert.ok(labels().includes("Which total"));
    await pick("config");
    assert.ok(labels().includes("Setting") && labels().includes("Or type its name"), labels().join(","));
    setValue(s.win, c().querySelector('[data-fd="source-id-typed"]'), "goal_amount", ["input", "change"]);
    assert.equal(w.actions[0].source_id, "goal_amount");
    await pick("twitch");
    assert.ok(labels().includes("Twitch API rule") && labels().includes("Response path"), labels().join(","));
    assert.equal("source_id" in w.actions[0], false, "a new kind starts clean");
    setValue(s.win, c().querySelector('[data-fd="twitch-path"]'), "data.0.view_count", ["input", "change"]);
    assert.equal(w.actions[0].twitch_path, "data.0.view_count");
    assert.ok(s.E.feedLocalProblems(t, w).includes("“Change a counter”: no Twitch API rule is picked for the live value."));
    await pick("runtime");
    assert.ok(labels().includes("Database path") && labels().includes("Database key"), labels().join(","));
    assert.equal("twitch_path" in w.actions[0], false);
    setValue(s.win, c().querySelector('[data-fd="runtime-path"]'), "scores", ["input", "change"]);
    assert.ok(s.E.feedLocalProblems(t, w).includes("“Change a counter”: the saved value needs both its Database path and its key."));
    assert.match(c().querySelector('[data-fd="act-problems"]').textContent, /needs both its Database path and its key/);
    const keyBox = c().querySelector('[data-fd="runtime-key"]');
    setValue(s.win, keyBox, "top", ["input", "change"]);
    assert.deepEqual(plain(s.E.feedLocalProblems(t, w)), []);
    assert.equal(c().querySelector('[data-fd="runtime-key"]'), keyBox, "typing doesn't redraw the card");
    assert.equal(c().querySelector('[data-fd="act-problems"]').hidden, true, "the warning goes as soon as the key is typed");
    assert.match(s.E.feedActionText(t, w.actions[0], 0), /^Add the saved value scores › top to “/);
    // an alert value with several alert kinds asks which one, like the Source step
    await pick("alert.quantity");
    assert.ok(labels().includes("Alert type"), labels().join(","));
    await pick("runtime");
    setValue(s.win, c().querySelector('[data-fd="runtime-path"]'), "scores", ["input", "change"]);
    setValue(s.win, c().querySelector('[data-fd="runtime-key"]'), "top", ["input", "change"]);
    fd(s, "save").click();
    await settle();
    await s.E.saveCurrent();
    await settle();
    const body = s.saved.at(-1);
    const model = body.model || body;
    const feed = model.elements.find((e) => e.id === t.id).data_feed.find((f) => f.label === "Live amount");
    const a = feed.actions[0];
    assert.deepEqual([a.amount, a.source, a.runtime_path, a.runtime_key, "alert_type_filter" in a], ["source", "runtime", "scores", "top", false]);
    // reopened, the fields show what was saved
    s.E.openFeedDialog(s.E.elementByIdFromModel(t.id), feed.id, { step: "action" });
    assert.deepEqual([c().querySelector('[data-fd="runtime-path"]').value, c().querySelector('[data-fd="runtime-key"]').value], ["scores", "top"]);
});

test("C2/D1: counters read by their picker name; a text that is one field reads by its name in the rail and cards", async () => {
    const s = await boot();
    const counter = await s.add("counter");
    const cid = counter.counter.counter_id;
    const t = await s.add("text");
    s.select(t.id);
    s.E.openFeedDialog(t, null, { step: "action" });
    const w = s.E.feedDialog.work;
    w.source.events = ["new-message"];
    w.actions = [{ target: "counter_adjust", options: { counter_id: cid, operation: "increment" }, amount: "fixed", fixed: 100 }];
    s.E.renderFeedDialog();
    const cname = actionCard(s, 0).querySelector('[data-fd="counter"] option[value="' + cid + '"]').textContent;
    assert.notEqual(cname, cid);
    assert.match(step(s, "action").textContent, new RegExp("Add 100 to “" + cname + "”"));
    assert.ok(fdTrace(s).includes("act:At 0 s: Add 100 to “" + cname + "”"), fdTrace(s).join(" | "));
    w.actions = [{ target: "set_text", options: {}, text: "{message}" }];
    s.E.renderFeedDialog();
    const rail = step(s, "action").textContent;
    assert.doesNotMatch(rail, /‹|“/, rail);
    assert.match(rail, / the Message/, rail);
    assert.match(s.E.feedActionText(t, w.actions[0], 0), /^[A-Z][a-z]+ the Message/);
    assert.doesNotMatch(s.E.feedActionText(t, w.actions[0], 0), /‹|“/);
    // more than one field (or words around it) is still quoted
    w.actions = [{ target: "set_text", options: {}, text: "Hi {username}" }];
    s.E.renderFeedDialog();
    assert.match(step(s, "action").textContent, /“Hi ‹Username›”/);
});

test("B1/B2/B4/B6: Twitch hint, formula chips and working, kept formulas and template outputs read by names", async () => {
    const s = await boot();
    const t = await s.add("text");
    s.select(t.id);
    s.E.openFeedDialog(t, null);
    const w = s.E.feedDialog.work;
    // B1: the hint names the live value the way the picker does
    tab(s, "twitch_api").click();
    await settle();
    const twRow = API.data_sources.sources.find((r) => r.id === "twitch");
    assert.match(fd(s, "tw-answer-hint").textContent, new RegExp("“" + twRow.label + "”"));
    // B2: chips show field names, the key is the tooltip; the working uses names too
    tab(s, "event").click();
    await settle();
    w.source.kind = "event";
    w.source.events = ["next_alert"];
    w.value.number = "max({amt_cheered}, {amount})";
    w.actions = [{ target: "set_text", options: {} }];
    s.E.feedDialog.step = "value";
    s.E.renderFeedDialog();
    const toks = fdMain(s).querySelectorAll(".ss-formula__tok--field");
    assert.deepEqual(toks.map((n) => n.textContent), ["Bits cheered", "Amount"]);
    assert.deepEqual(toks.map((n) => n.title || n.getAttribute("data-ss-tip")), ["{amt_cheered}", "{amount}"]);
    assert.doesNotMatch(fd(s, "result").textContent, /amt_cheered/);
    assert.match(fd(s, "result").textContent, /Bits cheered = /);
    // B4: switched to a live value, the kept formula still reads by the alert's names
    w.source.kind = "value";
    w.source.value = { kind: "data_source", source: "alert.amount" };
    s.E.renderFeedDialog();
    assert.match(step(s, "value").textContent, /Bits cheered/);
    assert.doesNotMatch(step(s, "value").textContent, /Amt cheered/);
    w.source.events = [];
    s.E.renderFeedDialog();
    assert.match(step(s, "value").textContent, /Bits cheered/, "the alerts' names when no earlier event is kept");
    // B6: another template's result: the check picks a field by name, the test event names a real template
    const out = API.data_catalog.template_outputs.find((r) => r.match && r.match.elementId && r.payload.some((p) => p.key === "elementId"));
    w.source.kind = "template_output";
    w.source.template_output = { template: out.template, event: out.event, match: { elementId: out.match.elementId } };
    w.value.number = "";
    s.E.feedDialog.step = "source";
    s.E.renderFeedDialog();
    const key = fd(s, "match-key");
    assert.equal(key.tagName, "SELECT");
    assert.equal(key.selectedOptions[0].textContent, "Block");
    assert.ok(key.querySelectorAll("option").every((o) => !/^elementId$|^template$/.test(o.textContent)));
    const sample = JSON.parse(fd(s, "sample").value);
    assert.equal(sample.template, out.template);
    assert.equal(sample.elementId, out.match.elementId);
    assert.ok(fdTrace(s).some((l) => /Only when Block is “/.test(l)), fdTrace(s).join(" | "));
});

test("D3: rules named for nobody get short names (no 'With a', 'this', 'the')", async () => {
    const s = await boot();
    const L = (type, feed) => s.E.ruleAutoLabel(type, feed);
    assert.equal(L("text", { actions: [{ target: "set_text" }], source: { kind: "streamdeck" } }), "Stream Deck key: replace text");
    assert.equal(L("text", { actions: [{ target: "set_text" }], source: { kind: "twitch_api" } }), "Twitch API: replace text");
    assert.equal(L("text", { actions: [{ target: "show_for" }, { target: "flash_class" }], source: { kind: "value" } }),
        "Live value: show for a few seconds, play animation");
    assert.equal(L("text", { actions: [{ target: "hide" }], source: { kind: "template_output" } }), "Another template: hide block");
});

test("A2: Behavior and Motion tabs and the rule window say block, never element", async () => {
    const s = await boot();
    const t = await s.add("text");
    s.select(t.id);
    const words = (root) => {
        const out = [root.textContent];
        root.querySelectorAll("*").forEach((n) => {
            for (const a of ["title", "aria-label", "placeholder", "data-ss-tip"]) {
                const v = n.getAttribute(a);
                if (v) { out.push(v); }
            }
        });
        return out.join(" \n ");
    };
    const bad = /\belements?\b/i;
    const near = (text) => (text.match(new RegExp(".{0,60}" + bad.source + ".{0,40}", "i")) || [""])[0];
    for (const id of ["#ss-pane-bindings", "#ss-pane-motion"]) {
        const text = words(s.$(id));
        assert.doesNotMatch(text, bad, id + ": " + near(text));
    }
    s.doc.querySelectorAll('.ss-tab[data-tab="bindings"], .ss-tab[data-tab="motion"]').forEach((tb) => {
        assert.doesNotMatch(words(tb) + " " + (tb.getAttribute("title") || ""), bad);
    });
    s.E.openFeedDialog(t, null);
    for (const st of ["source", "filter", "value", "action"]) {
        s.E.feedDialog.step = st;
        s.E.renderFeedDialog();
        const text = words(dlg(s));
        assert.doesNotMatch(text, bad, st + ": " + near(text));
    }
});
