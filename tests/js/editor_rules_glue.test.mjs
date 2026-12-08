// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// Rules merge, the editor's side of the engine's changes (editor.js): catalog describe lines with
// {options.<key>}, the "counter" option type, {nothing} as blank text, Start after 0, counter
// renames inside rules, preview test buttons with their own data, Twitch request ids, rule
// timelines (same cases as timing.py), start-hidden from rules and rules_version on save.

import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { plain, settle, ROOT } from "./helpers/env.mjs";
import { bootEditor, blankModel, control, setValue } from "./helpers/editor_env.mjs";

const TIMING = JSON.parse(fs.readFileSync(path.join(ROOT, "tests", "js", "fixtures", "rule_timing_cases.json"), "utf8"));

async function boot(extra = {}) {
    return bootEditor({ template: "zz", models: { zz: blankModel("zz", extra) } });
}

const dlg = (s) => s.doc.querySelector(".ss-fd");
const fdMain = (s) => dlg(s).querySelector(".ss-fd__main");
const actionCard = (s, i) => fdMain(s).querySelector('.ss-fd__action[data-action-index="' + i + '"]');
const fdTrace = (s) => dlg(s).querySelector('[data-fd="trace"]').querySelectorAll("li").map((li) => li.textContent);

test("describe lines fill {options.<key>}: the action's value, else the default, in words", async () => {
    const s = await boot();
    const t = await s.add("text");
    const flash = s.E.findFeedTarget("text", "flash_class");
    assert.match(flash.describe, /\{options\.class_name\}/, "the fixture catalog has the engine's describe line");
    const say = (action) => s.E.feedDescribeAction(flash, action, null, { text: "", value: "" }, flash.label);
    assert.equal(say({ target: "flash_class", options: {} }), "Play the Pop animation");
    assert.equal(say({ target: "flash_class", options: { class_name: "sporeShake" } }), "Play the Shake animation");
    assert.equal(say({ target: "flash_class", options: { class_name: "myWiggle" } }), "Play the myWiggle animation");
    assert.equal(say({ target: "flash_class", options: { class_name: "" } }), "Play the Pop animation", "blank falls back to the default");
    const showFor = s.E.findFeedTarget("text", "show_for");
    assert.equal(s.E.feedDescribeAction(showFor, { options: { seconds: 2.5 } }, null, {}, ""), "Show this block for 2.5 s");
    assert.equal(s.E.feedDescribeAction(showFor, { options: {} }, null, {}, ""), "Show this block for 5 s");
    // a choice reads as its label; a counter nobody picked says so
    const fake = { describe: "Turn {options.mode} for “{options.counter_id}”", options: [
        { key: "mode", default: "a", options: [{ id: "a", label: "Alpha" }, { id: "b", label: "Beta" }] },
        { key: "counter_id", type: "counter", default: "" }] };
    assert.equal(s.E.feedDescribeAction(fake, { options: { mode: "b" } }, null, {}, ""), "Turn Beta for “(none chosen)”");
    // the test panel's What happens uses it
    s.E.openFeedDialog(t, null, { step: "action" });
    const w = s.E.feedDialog.work;
    w.source.events = ["new-message"];
    w.actions = [{ target: "flash_class", options: { class_name: "sporeShake" } }];
    s.E.renderFeedDialog();
    assert.ok(fdTrace(s).includes("At 0 s: Play the Shake animation"), fdTrace(s).join(" | "));
});

test("an option of type counter is a picker of the template's counters", async () => {
    const s = await boot();
    const c = await s.add("counter");
    const cid = c.counter.counter_id;
    const got = [];
    const sel = s.E.feedOptionControl({ key: "counter_id", type: "counter", default: "" }, undefined, (v) => got.push(v));
    assert.equal(sel.tagName, "SELECT");
    assert.deepEqual(sel.querySelectorAll("option").map((o) => o.value), ["", cid]);
    setValue(s.win, sel, cid, ["change"]);
    setValue(s.win, sel, "", ["change"]);
    assert.deepEqual(got, [cid, undefined]);
    // one that is gone stays listed (and selected), marked as missing
    const gone = s.E.feedOptionControl({ key: "counter_id", type: "counter" }, "old_one", () => {});
    assert.equal(gone.value, "old_one");
    assert.match(gone.querySelectorAll("option").at(-1).textContent, /old_one \(not in this template\)/);
});

test("{nothing} is blank text: card words, the Text field's third choice and the preview", async () => {
    const s = await boot();
    const t = await s.add("text");
    const setText = s.E.findFeedTarget("text", "set_text").label;
    assert.equal(s.E.feedActionText(t, { target: "set_text", options: {}, text: "{nothing}" }, 0), setText + " (no text)");
    s.E.openFeedDialog(t, null, { step: "action" });
    const w = s.E.feedDialog.work;
    w.source.events = ["new-message"];
    w.actions = [{ target: "set_text", options: {}, text: "{nothing}" }];
    s.E.renderFeedDialog();
    const mode = actionCard(s, 0).querySelector('[data-fd="text-mode"]');
    assert.equal(mode.value, "blank");
    assert.deepEqual(mode.querySelectorAll("option").map((o) => o.textContent), ["Use the Value step's text", "Its own text", "No text (clears it)"]);
    assert.equal(actionCard(s, 0).querySelector('[data-fd="action-text"]'), null, "no template box to type in");
    assert.ok(fdTrace(s).includes("At 0 s: " + setText + ": no text (clears it)"), fdTrace(s).join(" | "));
    setValue(s.win, mode, "value", ["change"]);
    assert.equal("text" in w.actions[0], false);
    setValue(s.win, actionCard(s, 0).querySelector('[data-fd="text-mode"]'), "blank", ["change"]);
    assert.equal(w.actions[0].text, "{nothing}");
});

test("an action's own text previews like the overlay: the event's fields win, {value} is the shown value", async () => {
    const s = await boot();
    const item = { text: "item text", value: 3, shown: "3 subs", username: "fromItem" };
    const payload = { username: "fromEvent", value: 99 };
    assert.equal(s.E.feedActionTextPreview({ text: "{username}: {value} {text}" }, item, payload), "fromEvent: 3 subs item text");
    assert.equal(s.E.feedActionTextPreview({ text: "{style.name}" }, item, { style: { name: "dotted" } }), "dotted");
    assert.equal(s.E.feedActionTextPreview({ text: "a{nothing}b" }, item, payload), "ab");
    assert.equal(s.E.feedActionTextPreview({}, item, payload), "item text", "no own text: the Value step's text");
    assert.equal(s.E.feedPreviewRender("{a.b|upper}", { a: { b: "x" } }), "X", "dotted fields read like SporeFeedCore");
});

test("Start after 0 removes the wait key; a migrated 0 wait and a 0 s Show for stay as they are", async () => {
    const s = await boot();
    const t = await s.add("text");
    t.data_feed = [{ id: "rule1", v: 2, source: { kind: "event", events: ["new-message"] }, actions: [
        { target: "show_for", options: { seconds: 0, anim_in: "none" } },
        { target: "flash_class", options: {}, delay_ms: 0 }] }];
    s.E.readFeeds(t);
    assert.equal(t.data_feed[0].actions[1].delay_ms, 0, "load keeps the key (it runs in a later tick)");
    s.E.openFeedDialog(t, "rule1", { step: "action" });
    const w = s.E.feedDialog.work;
    const seconds = actionCard(s, 0).querySelector('[data-opt="seconds"]');
    assert.equal(seconds.value, "0", "shown as it is, not raised to the 0.1 s minimum");
    assert.equal(w.actions[0].options.seconds, 0);
    assert.equal(s.E.feedActionText(t, w.actions[0], 0), "Show for 0 s (no entrance animation)");
    assert.ok(fdTrace(s).includes("At 0 s: Show for 0 s (no entrance animation, hides again at 0 s)"), fdTrace(s).join(" | "));
    // saving without touching anything keeps both
    dlg(s).querySelector('[data-fd="save"]').click();
    await settle();
    const kept = s.E.elementByIdFromModel(t.id).data_feed[0];
    assert.deepEqual([kept.actions[0].options.seconds, kept.actions[1].delay_ms], [0, 0]);
    // the user typing 0 (or clearing it) removes the key
    s.E.openFeedDialog(s.E.elementByIdFromModel(t.id), "rule1", { step: "action" });
    setValue(s.win, actionCard(s, 1).querySelector('[data-fd="delay"]'), "0", ["change"]);
    assert.equal("delay_ms" in s.E.feedDialog.work.actions[1], false);
    setValue(s.win, actionCard(s, 1).querySelector('[data-fd="delay"]'), "", ["change"]);
    assert.equal("delay_ms" in s.E.feedDialog.work.actions[1], false);
    // a recipe never brings a wait
    for (const r of s.E.ruleRecipesFor(t)) {
        assert.ok((r.feed.actions || []).every((a) => !("delay_ms" in a)), r.id);
    }
});

test("renaming a counter rewrites rules that change it or read it", async () => {
    const s = await boot();
    const c = await s.add("counter");
    const old = c.counter.counter_id;
    const t = await s.add("text");
    t.data_feed = [{ id: "rule1", v: 2, source: { kind: "event", events: ["new-message"] }, actions: [
        { target: "counter_adjust", options: { counter_id: old, operation: "increment" }, amount: "source", source: "counter", source_id: old },
        { target: "counter_adjust", options: { counter_id: "someone_else" } }] }];
    s.E.readFeeds(t);
    s.E.pushHistory();
    s.select(c.id);
    setValue(s.win, control(s.$("#ss-pane-properties"), "Counter name (used in code)"), "deaths", ["change"]);
    const acts = s.E.elementByIdFromModel(t.id).data_feed[0].actions;
    assert.deepEqual([acts[0].options.counter_id, acts[0].source_id, acts[1].options.counter_id], ["deaths", "deaths", "someone_else"]);
    s.E.undo();
    assert.equal(s.E.elementByIdFromModel(t.id).data_feed[0].actions[0].options.counter_id, old, "one undo step");
});

test("preview test buttons send their own data; a rule's key button isn't listed twice", async () => {
    const s = await boot({
        streamdeck_options: { description: "", actions: { party: { name: "Party", event: "zz_party", default_data: { seconds: 4 } } } },
        preview_mocks: [
            { event: "twitch-api-response", label: "Twitch API response (t)", data: { success: true, requestId: "spore_tw_t_rule1" } },
            { event: "zz_party", label: "Stream Deck: Party", data: { seconds: 4 } },
        ],
    });
    s.E.renderPreviewMockToolbar();
    const host = s.$("#ss-preview-mocks");
    assert.deepEqual(host.children.map((g) => g.children.map((c) => c.textContent)),
        [["Other:", "Twitch API response (t)"], ["Stream Deck:", "Party"]]);
    host.querySelectorAll("button").find((b) => b.textContent === "Twitch API response (t)").click();
    await settle();
    const sent = s.fetch.calls.filter((c) => c.url.includes("/preview/emit")).map((c) => JSON.parse(c.body));
    assert.deepEqual(plain(sent), [{ token: s.E.state.previewToken, event: "twitch-api-response", data: { success: true, requestId: "spore_tw_t_rule1" } }]);
});

test("Twitch API request ids come from SporeFeedCore (element and rule id cleaned the same way)", async () => {
    const s = await boot();
    const t = await s.add("text");
    t.id = "my block!";
    t.data_feed = [{ id: "rule-1", v: 2, label: "Who", source: { kind: "twitch_api", twitch_api: { endpoint: "https://api.twitch.tv/helix/users" } }, actions: [] }];
    s.E.readFeeds(t);
    assert.equal(s.E.feedTwitchRequestId(t, t.data_feed[0]), "spore_tw_my_block__rule_1");
    assert.equal(s.E.feedTwitchRequestId(t, t.data_feed[0]), s.win.SporeFeedCore.twitchRequestId("my block!", "rule-1"));
    assert.deepEqual(plain(s.E.listTwitchBindingIds()), [{ id: "spore_tw_my_block__rule_1", label: "Who (my block!)" }]);
});

test("element timelines count rules like timing.py (shared cases)", async () => {
    const s = await boot();
    for (const c of TIMING.cases) {
        assert.equal(s.E.elementTimelineMs(JSON.parse(JSON.stringify(c.element))), c.expected_ms, c.name);
    }
    // the template's minimum length follows a rule's chain
    const t = await s.add("text");
    t.data_feed = [{ id: "r", v: 2, source: { kind: "event", events: ["x"] }, timing: { delay_ms: 1000 },
        actions: [{ target: "flash_class", options: { duration_ms: 500 }, delay_ms: 2000 }] }];
    assert.equal(s.win.SporeStudioEditor.durationInfo().min, 3.5);
    t.data_feed[0].enabled = false;
    assert.equal(s.win.SporeStudioEditor.durationInfo().timed, false);
});

test("Auto visibility follows enabled rules that show the block", async () => {
    const s = await boot();
    const t = await s.add("text");
    t.data_feed = [{ id: "r", v: 2, enabled: false, source: { kind: "event", events: ["x"] }, actions: [{ target: "show_for", options: {} }] }];
    assert.equal(s.E.elementHasShowBinding(t), false, "a rule that is off doesn't hide it");
    t.data_feed[0].enabled = true;
    assert.equal(s.E.elementHasShowBinding(t), true);
    assert.equal(s.E.resolvedStartHidden(t), true);
    t.start_hidden = false;
    assert.equal(s.E.resolvedStartHidden(t), false, "an explicit choice (the engine writes one for older templates) wins");
    t.data_feed[0].actions = [{ target: "set_text", options: {} }];
    delete t.start_hidden;
    assert.equal(s.E.elementHasShowBinding(t), false);
});

test("the model's rules_version is kept when the template saves", async () => {
    const s = await boot({ rules_version: 2 });
    await s.add("text");
    await s.E.saveCurrent();
    await settle();
    const body = s.saved.at(-1);
    assert.equal((body.model || body).rules_version, 2);
});
