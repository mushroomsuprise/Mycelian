// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// The Rule window's frame and its Source, Filter and Value steps after the Rules merge QA round:
// the alert-system warning, recipe confirm, focus after rebuilds, picked state for screen readers,
// hidden alert-system fields, checks that explain themselves, a test event that passes the rule's
// own checks, plain wording, and source tabs that don't change the rule until something is picked.

import test from "node:test";
import assert from "node:assert/strict";
import { plain, settle } from "./helpers/env.mjs";
import { bootEditor, blankModel, control, buttonByText, setValue } from "./helpers/editor_env.mjs";

async function boot(extra = {}) {
    return bootEditor({ template: "zz", models: { zz: blankModel("zz", extra) } });
}

const dlg = (s) => s.doc.querySelector(".ss-fd");
const fd = (s, name) => dlg(s).querySelector('[data-fd="' + name + '"]');
const fdMain = (s) => dlg(s).querySelector(".ss-fd__main");
const fdTrace = (s) => fd(s, "trace").querySelectorAll("li").map((li) => li.className.replace("ss-fd__trace-", "") + ":" + li.textContent);
const step = (s, id) => dlg(s).querySelector('.ss-fd__step[data-step="' + id + '"]');
const lastBox = (s) => { const b = s.doc.querySelectorAll(".ss-create-overlay"); return b[b.length - 1]; };

async function textRule(s, feed) {
    const t = await s.add("text");
    t.data_feed = [s.E.normalizeFeed(Object.assign({ id: "feed1", actions: [{ target: "show" }] }, feed))];
    return t;
}

/* ------------------------------------------------------------------ W1 alert system */

test("W1: React when names the alert this overlay doesn't get, warns, fails the step and stops the test", async () => {
    const s = await boot({ alert_system: "queue" });
    const t = await textRule(s, { source: { kind: "event", events: ["next_alert"] }, filters: { alert_types: ["follow"] } });
    s.E.openFeedDialog(t, "feed1");
    const react = fd(s, "react");
    assert.deepEqual(react.querySelectorAll("option").map((o) => o.textContent), [
        "Automatic (whichever this overlay receives)", "The alert plays on stream (queued)",
        "As soon as it arrives (this overlay doesn't get it)"]);
    assert.equal(fd(s, "alert-miss"), null, "the queued alert is fine");
    setValue(s.win, react, "arrive", ["change"]);
    await settle();
    assert.match(fd(s, "alert-miss").textContent, /^⚠ This rule never runs\. This overlay is set to “Wait its turn”/);
    assert.equal(fd(s, "react").getAttribute("aria-describedby"), fd(s, "alert-miss").id);
    assert.match(step(s, "source").className, /is-problem/);
    const tr = fdTrace(s);
    assert.ok(tr.some((l) => /^fail:This overlay is set to “Wait its turn”/.test(l)), tr.join("\n"));
    assert.equal(tr[tr.length - 1], "fail:Stops here: this rule never runs on this overlay.");
    // a rule switched off for this reason says why
    s.E.feedDialog.work.enabled = false;
    s.E.renderFeedDialog();
    assert.match(fdTrace(s)[0], /^info:This rule is off because this overlay doesn't get the alert it listens to/);
    // an instant overlay flags the queued alert instead
    s.E.state.model.alert_system = "instant";
    s.E.renderFeedDialog();
    assert.equal(fd(s, "alert-miss"), null);
    assert.match(fd(s, "react").querySelectorAll("option")[1].textContent, /queued\) \(this overlay doesn't get it\)$/);
});

/* ------------------------------------------------------------------ W2 recipes */

test("W2: a recipe chip in a rule with a setup asks first; Keep my rule changes nothing and keeps focus", async () => {
    const s = await boot();
    const t = await textRule(s, { label: "Mine", source: { kind: "event", events: ["next_alert"] }, filters: { alert_types: ["raid"] },
        actions: [{ target: "show" }, { target: "hide" }] });
    s.E.openFeedDialog(t, "feed1");
    const chip = fdMain(s).querySelector(".ss-chip-btn--recipe");
    assert.ok(chip.getAttribute("data-recipe"));
    chip.focus();
    chip.click();
    await settle();
    let box = lastBox(s);
    assert.match(box.querySelector(".ss-modal__title").textContent, /^Replace this rule's setup with “.+”\?$/);
    buttonByText(box, "Keep my rule").click();
    await settle();
    const w = s.E.feedDialog.work;
    assert.deepEqual(plain(w.actions.map((a) => a.target)), ["show", "hide"], "nothing replaced");
    assert.equal(s.doc.activeElement, chip, "focus back on the chip");
    const id = chip.getAttribute("data-recipe");
    chip.click();
    await settle();
    buttonByText(lastBox(s), "Replace").click();
    await settle();
    assert.notDeepEqual(plain(s.E.feedDialog.work.actions.map((a) => a.target)), ["show", "hide"]);
    assert.equal(s.E.feedDialog.work.label, "Mine", "a typed name stays");
    assert.equal(s.doc.activeElement && s.doc.activeElement.getAttribute("data-recipe"), id, "focus stays on the recipe");
    s.E.closeFeedDialog();
    // a brand-new rule nobody touched takes the recipe right away
    s.E.openFeedDialog(t, null);
    const before = s.doc.querySelectorAll(".ss-create-overlay").length;
    fdMain(s).querySelector(".ss-chip-btn--recipe").click();
    await settle();
    assert.equal(s.doc.querySelectorAll(".ss-create-overlay").length, before, "no confirm for an untouched new rule");
});

/* ------------------------------------------------------------------ W5 / U7 focus and scroll */

test("W5/U7: Back and Next keep focus in the footer; a new step starts at its top; chips and checks keep focus", async () => {
    const s = await boot();
    const t = await textRule(s, { source: { kind: "event", events: ["next_alert", "poll_state"] } });
    s.E.openFeedDialog(t, "feed1");
    fd(s, "next").focus();
    fd(s, "next").click();
    assert.equal(s.E.feedDialog.step, "filter");
    assert.equal(s.doc.activeElement, fd(s, "next"));
    fd(s, "next").click();
    fd(s, "next").click();
    assert.equal(s.E.feedDialog.step, "action");
    assert.equal(s.doc.activeElement, fd(s, "save"), "no Next on the last step: Save rule");
    fd(s, "back").focus();
    fd(s, "back").click();
    fd(s, "back").click();
    fd(s, "back").click();
    assert.equal(s.E.feedDialog.step, "source");
    assert.equal(s.doc.activeElement, fd(s, "next"), "no Back on the first step: Next");
    // the step's own scroll is restored on redraws, reset on a step change
    fdMain(s).scrollTop = 140;
    s.E.feedDialogGo("filter");
    assert.equal(fdMain(s).scrollTop, 0);
    // checks: + Add a check lands on the new check's field; Remove on the next one, then on + Add a check
    fd(s, "check-add").click();
    await settle();
    assert.equal(s.doc.activeElement, fdMain(s).querySelector('[data-check="0"] [data-fd="check-field"]'));
    fd(s, "check-add").click();
    await settle();
    assert.equal(s.doc.activeElement, fdMain(s).querySelector('[data-check="1"] [data-fd="check-field"]'));
    fdMain(s).querySelector('[data-check="0"] [data-fd="check-remove"]').click();
    await settle();
    assert.equal(s.doc.activeElement, fdMain(s).querySelector('[data-check="0"] [data-fd="check-field"]'));
    fdMain(s).querySelector('[data-check="0"] [data-fd="check-remove"]').click();
    await settle();
    assert.equal(s.doc.activeElement, fd(s, "check-add"));
    // Listening to: removing a chip lands on the next chip, then on the open category
    s.E.feedDialogGo("source");
    const chips = () => fdMain(s).querySelectorAll('[data-fd="chosen"]');
    assert.equal(chips().length, 2);
    assert.match(chips()[0].getAttribute("aria-label"), /^Stop listening to Alert/);
    chips()[0].click();
    await settle();
    assert.equal(s.doc.activeElement, chips()[0]);
    chips()[0].click();
    await settle();
    assert.ok(s.doc.activeElement && s.doc.activeElement.classList.contains("ss-fd__cat"), "the open category");
});

/* ------------------------------------------------------------------ W7 / W8 screen readers */

test("W7/W8: cards say whether they are picked; checks, formula, search and the test event have names", async () => {
    const s = await boot();
    const t = await textRule(s, { source: { kind: "event", events: ["next_alert"] }, filters: { alert_types: ["follow"] } });
    s.E.openFeedDialog(t, "feed1");
    const kinds = fdMain(s).querySelectorAll(".ss-fd__kinds .ss-fd__card");
    assert.equal(fdMain(s).querySelector(".ss-fd__kinds").getAttribute("aria-label"), "Alert kinds");
    assert.deepEqual(kinds.slice(0, 2).map((c) => c.getAttribute("aria-pressed")), ["false", "true"]);
    assert.equal(fdMain(s).querySelector('.ss-fd__cat[data-cat="alerts"]').getAttribute("aria-current"), "true");
    assert.equal(fd(s, "search").getAttribute("aria-label"), "Search events");
    assert.equal(fd(s, "sample").getAttribute("aria-label"), "Test event data");
    const other = fdMain(s).querySelector(".ss-fd__cat:not(.is-on)");
    other.click();
    await settle();
    const ev = fdMain(s).querySelector(".ss-fd__card[data-event]");
    assert.equal(ev.getAttribute("aria-pressed"), "false");
    ev.click();
    await settle();
    assert.equal(fdMain(s).querySelector('.ss-fd__card[data-event="' + ev.getAttribute("data-event") + '"]').getAttribute("aria-pressed"), "true");
    s.E.feedDialogGo("filter");
    fd(s, "check-add").click();
    await settle();
    const row = fdMain(s).querySelector('[data-check="0"]');
    assert.deepEqual(["check-field", "check-op", "check-value", "check-remove"].map((n) => row.querySelector('[data-fd="' + n + '"]').getAttribute("aria-label")),
        ["Check 1 field", "Check 1 test", "Check 1 value", "Remove check 1"]);
    s.E.feedDialog.valueForce = true;
    s.E.feedDialogGo("value");
    assert.equal(fd(s, "formula").getAttribute("aria-label"), "Formula");
    const chip = fdMain(s).querySelector(".ss-fd__palette .ss-chip-btn--field");
    assert.match(chip.getAttribute("aria-label"), /^Add .+ to the formula$/);
    buttonByText(fdMain(s), "Text").click();
    await settle();
    assert.equal(fd(s, "text-field").getAttribute("aria-label"), "Insert a field");
});

/* ------------------------------------------------------------------ W9 plumbing, W26 names, U14 chips */

test("W9/W26/U14: alert-system fields are hidden everywhere; fields keep one name; Source chips are plain labels", async () => {
    const s = await boot();
    const t = await textRule(s, { source: { kind: "event", events: ["instant_alert", "next_alert"] } });
    const keys = s.E.feedPayloadFields(s.E.readFeeds(t)[0]).map((f) => f.key);
    for (const k of ["queue_seq", "queue_holders", "gif_dir", "hold_queue_only"]) { assert.ok(!keys.includes(k), k); }
    // the queued alert's names win whichever React when is picked
    const amount = s.E.feedPayloadFields(s.E.readFeeds(t)[0]).find((f) => f.key === "amount");
    if (amount) { assert.equal(amount.label, s.E.registryEvent("next_alert").payload.find((f) => f.key === "amount").label); }
    s.E.openFeedDialog(t, "feed1");
    assert.equal("queue_seq" in JSON.parse(fd(s, "sample").value), false, "not in the test event");
    // Source chips: a labelled list of spans, not buttons or tab stops
    const box = fdMain(s).querySelector(".ss-fd__fields");
    assert.equal(box.getAttribute("role"), "list");
    assert.ok(box.getAttribute("aria-labelledby"));
    assert.equal(box.querySelectorAll("button").length, 0);
    assert.ok(box.querySelectorAll('[role="listitem"]').length > 3);
    assert.ok(!box.textContent.includes("Queue completion id"));
    s.E.feedDialogGo("filter");
    assert.equal(control(fdMain(s), "Queue completion id"), null, "no queue-id select");
    fd(s, "check-add").click();
    await settle();
    const opts = fdMain(s).querySelector('[data-fd="check-field"]').querySelectorAll("option").map((o) => o.textContent);
    assert.equal(opts[0], "Pick a field…");
    assert.ok(opts.includes("Username") && !opts.some((o) => /queue|\([a-z]+_[a-z_]+\)/i.test(o)), opts.join(","));
    s.E.feedDialog.valueForce = true;
    s.E.feedDialogGo("value");
    buttonByText(fdMain(s), "Text").click();
    await settle();
    const ins = fd(s, "text-field").querySelectorAll("option").map((o) => o.textContent);
    assert.ok(ins.includes("Username") && !ins.some((o) => o.includes("{") || /queue|GIF directory/i.test(o)), ins.join(","));
    // Insert a field goes in at the caret
    const text = fd(s, "text");
    setValue(s.win, text, "Hi  there", ["input"]);
    text.setSelectionRange(3, 3);
    setValue(s.win, fd(s, "text-field"), "username", ["change"]);
    assert.equal(s.E.feedDialog.work.value.text, "Hi {username} there");
});

/* ------------------------------------------------------------------ W16 / W17 checks */

test("W16/W17: checks that can't work say why, mark the step and the card; a blank check reads as such", async () => {
    const s = await boot();
    const t = await textRule(s, { source: { kind: "event", events: ["next_alert"] } });
    const P = (rule) => s.E.feedCheckProblem(rule);
    assert.equal(P({ field: "" }), "pick a field.");
    assert.match(P({ field: "a", op: "regex", value: "[" }), /pattern can't be read/);
    assert.equal(P({ field: "a", op: "regex", value: "^win$" }), "");
    assert.match(P({ field: "a", op: "between", value: "5" }), /lowest and the highest/);
    assert.equal(P({ field: "a", op: "between", value: "5, 10" }), "");
    assert.equal(P({ field: "a", op: "gt", value: "abc" }), "type a number.");
    assert.match(P({ field: "a", op: "in_list", value: " , " }), /one or more values/);
    assert.equal(P({ field: "a", op: "eq", value: "" }), "", "equals blank is a real check");
    s.E.openFeedDialog(t, "feed1", { step: "filter" });
    fd(s, "check-add").click();
    await settle();
    assert.match(fd(s, "check-problem").textContent, /^⚠ Check 1: pick a field\./);
    assert.match(step(s, "filter").className, /is-problem/);
    assert.match(step(s, "filter").textContent, /A check with no field ⚠/);
    assert.ok(fdTrace(s).some((l) => /Check 1 has no field picked yet/.test(l)), fdTrace(s).join("\n"));
    assert.ok(!fdTrace(s).some((l) => /^\w+: is /.test(l) || l.includes(": is ")), "no ' is ' line");
    const w = s.E.feedDialog.work;
    w.filters.rules = [{ field: "amount", op: "gt", value: "abc" }];
    s.E.renderFeedDialog();
    assert.match(fd(s, "check-problem").textContent, /Check 1: type a number/);
    assert.equal(fdMain(s).querySelector('[data-fd="check-value"]').getAttribute("aria-describedby"), fd(s, "check-problem").id);
    assert.ok(fdTrace(s).some((l) => /^fail:.+is greater than “?abc”?: type a number\.$/.test(l)), fdTrace(s).join("\n"));
    assert.ok(s.E.feedLocalProblems(t, w).includes("Check 1: type a number."), "the card and the save toast say so too");
    // typing fixes it live
    const val = fdMain(s).querySelector('[data-fd="check-value"]');
    setValue(s.win, val, "5", ["input"]);
    assert.equal(fd(s, "check-problem").hidden, true);
    assert.doesNotMatch(step(s, "filter").className, /is-problem/);
    // operators read in plain words; hints move into the placeholder
    const ops = fdMain(s).querySelector('[data-fd="check-op"]').querySelectorAll("option").map((o) => o.textContent);
    assert.ok(!ops.some((o) => /regex|\(/.test(o)), ops.join(","));
    setValue(s.win, fdMain(s).querySelector('[data-fd="check-op"]'), "between", ["change"]);
    await settle();
    assert.match(fdMain(s).querySelector('[data-fd="check-value"]').placeholder, /lowest, highest/);
});

/* ------------------------------------------------------------------ W11 sample passes the checks */

test("W11: the test event passes the rule's own checks where it can, so What happens reaches the actions", async () => {
    const s = await boot();
    const sample = (feed) => s.E.feedSamplePayload(s.E.normalizeFeed(feed), null);
    const raid = sample({ source: { kind: "event", events: ["next_alert"] }, filters: { alert_types: ["raid"],
        rules: [{ field: "raider_count", op: "eq", value: "10" }], users_allow: "Ann, bob" } });
    assert.equal(raid.alert_type, "raid");
    assert.equal(raid.raider_count, 10, "kept a number");
    const sub = sample({ source: { kind: "event", events: ["next_alert"] }, filters: { alert_types: ["sub"], tier: "3",
        rules: [{ field: "message", op: "contains", value: "hype" }] } });
    assert.deepEqual([sub.alert_type, sub.tier, sub.message], ["sub", 3, "hype"], "the tier as real alerts send it");
    assert.equal(raid.username, "Ann");
    const nested = sample({ source: { kind: "event", events: ["steam_data_update"] }, filters: { rules: [{ field: "last_unlock.name", op: "eq", value: "Win" }] } });
    assert.equal(nested["last_unlock.name"], "Win", "the sample's own flat key");
    const deep = {};
    s.E.feedSetPath(deep, "data.data.0.login", "ann");
    assert.deepEqual(plain(deep), { data: { data: [{ login: "ann" }] } }, "a real nested path, as in a Twitch answer");
    const ops = sample({ source: { kind: "event", events: ["next_alert"] }, filters: { rules: [
        { field: "amount", op: "gt", value: "100" }, { field: "gift_qty", op: "between", value: "4, 9" },
        { field: "username", op: "ne", value: "StreamFan42" }, { field: "currency", op: "in_list", value: "EUR, GBP" },
        { field: "message", op: "empty" }] } });
    assert.deepEqual([ops.alert_type, ops.amount, ops.username !== "StreamFan42", ops.currency, ops.message],
        ["donation", 101, true, "EUR", ""]);
    assert.equal("gift_qty" in ops, false, "no real alert has a tip and gifted subs, so the test doesn't claim one");
    for (const value of ["4, 9", "9, 4"]) {
        assert.equal(sample({ source: { kind: "event", events: ["next_alert"] }, filters: { rules: [{ field: "gift_qty", op: "between", value }] } }).gift_qty, 4);
    }
    assert.equal(sample({ source: { kind: "event", events: ["next_alert"] }, filters: { rules: [{ field: "alert_name", op: "regex", value: "^Hydrate$" }] } }).alert_name, "Hydrate");
    const blocked = sample({ source: { kind: "event", events: ["next_alert"] }, filters: { users_block: "streamfan42" } });
    assert.notEqual(blocked.username.toLowerCase(), "streamfan42");
    // "Any check": one passing check is enough
    const any = sample({ source: { kind: "event", events: ["next_alert"] }, filters: { match: "any", rules: [
        { field: "amount", op: "gt", value: "500" }, { field: "amount", op: "lt", value: "0" }] } });
    assert.equal(any.amount, 501);
    // Twitch answers and Stream Deck keys get their checks too
    const tw = sample({ source: { kind: "twitch_api", twitch_api: { endpoint: "https://api.twitch.tv/helix/users" } },
        filters: { rules: [{ field: "success", op: "eq", value: "false" }] } });
    assert.equal(tw.success, false);
    // a pattern that can't be written out stays as it is, and the trace says how to try it
    const t = await textRule(s, { source: { kind: "event", events: ["next_alert"] }, filters: { rules: [{ field: "message", op: "regex", value: "^h.+o$" }] } });
    s.E.openFeedDialog(t, "feed1");
    const tr = fdTrace(s);
    assert.equal(tr[tr.length - 1], "info:To see what the actions do, change the Test event so it passes.");
    s.E.closeFeedDialog();
    // the old rule from the QA report (raider count 10) now reaches its action
    const r = await textRule(s, { source: { kind: "event", events: ["next_alert"] }, filters: { alert_types: ["raid"], rules: [{ field: "raider_count", op: "eq", value: "10" }] } });
    s.E.openFeedDialog(r, "feed1");
    assert.ok(fdTrace(s).some((l) => l === "ok:Raider count is 10"), fdTrace(s).join("\n"));
    assert.ok(fdTrace(s).some((l) => l.startsWith("act:")));
    // a new check updates a sample nobody edited; an edited sample is kept
    s.E.feedDialog.work.filters.rules.push({ field: "quantity", op: "gte", value: "50" });
    s.E.renderFeedDialog();
    assert.equal(JSON.parse(fd(s, "sample").value).quantity, 50);
    s.E.feedDialog.sampleText = JSON.stringify({ alert_type: "raid", raider_count: 10, amount: 77 });
    s.E.feedDialog.work.filters.rules.push({ field: "amount", op: "lte", value: "90" });
    s.E.renderFeedDialog();
    assert.equal(JSON.parse(fd(s, "sample").value).amount, 77, "the user's sample stays");
});

/* ------------------------------------------------------------------ W12 / W15 / U17 / U18 summaries */

test("W12/W15/U17/U18: rail and card summaries use field names, tier names, alert kinds and capitals", async () => {
    const s = await boot();
    const F = (feed) => s.E.normalizeFeed(feed);
    assert.equal(s.E.feedFilterSummary(F({ source: { kind: "event", events: ["next_alert"] }, filters: { alert_types: ["follow"] } })), "Follow only");
    assert.equal(s.E.feedFilterSummary(F({ source: { kind: "event", events: ["next_alert"] }, filters: { alert_types: ["sub"], tier: "3000" } })), "Sub only · Tier 3 only");
    assert.equal(s.E.feedFilterSummary(F({ source: { kind: "event", events: ["next_alert"] }, filters: { rules: [{ field: "raider_count", op: "eq", value: "10" }] } })),
        "Raider count is 10");
    assert.equal(s.E.feedFilterSummary(F({ source: { kind: "twitch_api" }, filters: { rules: [{ field: "success", op: "eq", value: "true" }] } })), "Worked is yes");
    assert.equal(s.E.feedFilterSummary(F({ source: { kind: "value", value: { source: "stats" } }, filters: { alert_types: ["follow"] } })), "Everything gets through",
        "a live value ignores alert kinds");
    assert.equal(s.E.feedSourceSummary(F({ source: { kind: "event", events: [] } })), "No event chosen");
    assert.equal(s.E.feedSourceSummary(F({ source: { kind: "value", value: { source: "alert.username", alert_type_filter: "follow" } } })), "Username (Follow only)");
    const sample = s.E.feedSamplePayload(F({ source: { kind: "value", value: { source: "alert.username" } } }), null);
    assert.deepEqual(plain(sample), { value: "StreamFan42" }, "a text live value gets words, not 1");
    const outs = s.E.state.catalog.template_outputs;
    if (outs && outs.length) {
        const o = outs[0];
        const got = s.E.feedSourceSummary(F({ source: { kind: "template_output", template_output: { template: o.template, event: o.event, match: o.match } } }));
        assert.ok(got.startsWith((o.template_label || s.E.feedHumanize(o.template)) + " – "), got);
        assert.ok(!/_/.test(got), got);
    }
    // the trace: "No checks", tier names, plain user lines
    const t = await textRule(s, { source: { kind: "event", events: ["next_alert"] }, filters: { tier: "2", users_allow: "ann" } });
    s.E.openFeedDialog(t, "feed1");
    const tr = fdTrace(s);
    assert.ok(tr.includes("ok:Sub tier is Tier 2"), tr.join("\n"));
    assert.ok(tr.includes("ok:The user is in “Only these users”"), tr.join("\n"));
    s.E.closeFeedDialog();
    const plainRule = await textRule(s, { source: { kind: "event", events: ["poll_state"] } });
    s.E.openFeedDialog(plainRule, "feed1");
    assert.ok(fdTrace(s).includes("ok:No checks, so every event counts"));
});

/* ------------------------------------------------------------------ W13 wording */

test("W13: plain words in the Source and Filter steps (no developer descriptions, ms, request ids or key ids)", async () => {
    const s = await boot({ streamdeck_options: { description: "", actions: { k1: { name: "Logo", description: "", event: "zz_k1", default_data: {} },
        k2: { name: "Hype", description: "", event: "zz_k2", default_data: { who: "mod" } } } } });
    const t = await textRule(s, { source: { kind: "event", events: ["new-message"] } });
    s.E.openFeedDialog(t, "feed1");
    const chat = fdMain(s).querySelector('.ss-fd__card[data-event="new-message"]');
    if (chat) {
        assert.equal(chat.querySelector("span").textContent, "Someone sends a message in your Twitch chat.");
        assert.doesNotMatch(chat.textContent, /payload|ingested/);
    }
    s.E.feedDialogGo("filter");
    const labels = fdMain(s).querySelectorAll(".ss-form-row label").map((l) => l.textContent);
    assert.ok(labels.includes("Cooldown") && labels.includes("Ignore repeats for"), labels.join(","));
    assert.ok(!labels.some((l) => /\(ms\)/.test(l)));
    setValue(s.win, control(fdMain(s), "Cooldown"), "1.5", ["change"]);
    assert.equal(s.E.feedDialog.work.filters.cooldown_ms, 1500);
    assert.equal(control(fdMain(s), "Cooldown").value, "1.5");
    // Stream Deck: key cards say what they send, not their ids
    s.E.feedDialogGo("source");
    dlg(s).querySelector('.ss-fd__tab[data-tab="streamdeck"]').click();
    await settle();
    const cards = fdMain(s).querySelectorAll(".ss-fd__card[data-sdkey]").map((c) => c.textContent);
    assert.deepEqual(plain(cards), ["LogoSends no extra data", "HypeSends who"]);
    // W25: a picked key with no data says so
    fdMain(s).querySelector('.ss-fd__card[data-sdkey="k1"]').click();
    await settle();
    assert.match(fdMain(s).querySelector(".ss-fd__fields").textContent, /^This key sends no extra data\./);
    // A live value: no "(ms)", plain groups, one "Any alert type"
    dlg(s).querySelector('.ss-fd__tab[data-tab="value"]').click();
    await settle();
    const sel = control(fdMain(s), "Live value");
    assert.equal(sel.querySelector("option").textContent, "Choose a live value…");
    assert.ok(!sel.querySelectorAll("optgroup").some((g) => g.label === "Alert payload"));
    assert.ok(control(fdMain(s), "Re-read every"));
    setValue(s.win, sel, "alert.username", ["change"]);
    await settle();
    const at = control(fdMain(s), "Alert type");
    if (at) {
        const anyCount = at.querySelectorAll("option").filter((o) => /any alert type/i.test(o.textContent)).length;
        assert.equal(anyCount, 1, "U12: any once");
        setValue(s.win, at, "follow", ["change"]);
        await settle();
        assert.equal("fallback" in s.E.feedDialog.work.source.value, false, "U1: no number fallback for a name");
        assert.match(fd(s, "before-first").textContent, /^Text shown before the first value/);
    }
    // Another template: plain labels and summary
    dlg(s).querySelector('.ss-fd__tab[data-tab="template_output"]').click();
    await settle();
    assert.match(step(s, "source").textContent, /Another template – pick an output/);
    assert.ok(control(fdMain(s), "Template and result") && control(fdMain(s), "Result name"));
});

/* ------------------------------------------------------------------ W18 formula */

test("W18: a formula field the source doesn't send, or a result that isn't a number, is flagged", async () => {
    const s = await boot();
    const t = await textRule(s, { source: { kind: "event", events: ["next_alert"] }, actions: [{ target: "set_text" }] });
    s.E.openFeedDialog(t, "feed1", { step: "value" });
    s.E.feedDialog.valueForce = true;
    s.E.renderFeedDialog();
    buttonByText(fdMain(s), "Number").click();
    await settle();
    setValue(s.win, fd(s, "formula"), "{amount} * 2 + {nosuchfield}", ["input"]);
    const warn = fd(s, "formula-warn");
    assert.equal(warn.hidden, false);
    assert.match(warn.textContent, /\{nosuchfield\} isn't a field this source sends/);
    assert.match(warn.textContent, /not a number/);
    assert.match(step(s, "value").className, /is-problem/);
    assert.deepEqual(plain(s.E.feedFormulaUnknownFields(s.E.feedDialog.work)), ["nosuchfield"]);
    setValue(s.win, fd(s, "formula"), "{amount} * 2", ["input"]);
    assert.equal(fd(s, "formula-warn").hidden, true);
    assert.doesNotMatch(step(s, "value").className, /is-problem/);
    setValue(s.win, fd(s, "formula"), "{amount} > 3", ["input"]);
    assert.match(fd(s, "formula-warn").textContent, /yes or no/);
    // dotted paths into a known object field are fine (Twitch answers)
    const tw = s.E.normalizeFeed({ source: { kind: "twitch_api" }, value: { number: "{data.data.0.id} + 1" } });
    assert.deepEqual(plain(s.E.feedFormulaUnknownFields(tw)), []);
});

/* ------------------------------------------------------------------ W20 / W21 / W10 */

test("W20/W21/W10: the Value step counts who uses its text; amount kinds drop stale keys; number boxes show what is kept", async () => {
    const s = await boot();
    const t = await textRule(s, { source: { kind: "event", events: ["next_alert"] },
        actions: [{ target: "set_text", text: "{username}!" }, { target: "set_text", text: "{nothing}" }, { target: "show" }] });
    s.E.openFeedDialog(t, "feed1", { step: "value" });
    s.E.feedDialog.valueForce = true;
    s.E.renderFeedDialog();
    assert.equal(fd(s, "own-text").textContent,
        "1 action writes its own text and 1 action clears the text (set on the Action step). No action uses the Text made here.");
    s.E.feedDialog.work.actions.push({ target: "set_text", options: {} });
    s.E.renderFeedDialog();
    assert.match(fd(s, "own-text").textContent, /1 other action uses the Text made here\.$/);
    // W20: "Its own text" again brings back what was typed
    s.E.feedDialogGo("action");
    const card0 = () => fdMain(s).querySelector('.ss-fd__action[data-action-index="0"]');
    setValue(s.win, card0().querySelector('[data-fd="text-mode"]'), "value", ["change"]);
    await settle();
    setValue(s.win, card0().querySelector('[data-fd="text-mode"]'), "own", ["change"]);
    await settle();
    assert.equal(s.E.feedDialog.work.actions[0].text, "{username}!");
    s.E.closeFeedDialog();
    // W21: switching the counter amount kind leaves only that kind's keys
    const c = await s.add("counter");
    c.data_feed = [s.E.normalizeFeed({ id: "feed1", source: { kind: "event", events: ["next_alert"] },
        actions: [{ target: "counter_adjust", options: { counter_id: c.id, operation: "increment" }, amount: "random_float", min: 1, max: 5, decimals: 2 }] })];
    s.E.openFeedDialog(c, "feed1", { step: "action" });
    const amountSel = () => fdMain(s).querySelector('.ss-fd__action [data-fd="amount"]');
    if (amountSel() && amountSel().querySelector('option[value="source"]')) {
        setValue(s.win, amountSel(), "source", ["change"]);
        await settle();
        const a = s.E.feedDialog.work.actions[0];
        assert.deepEqual(["min", "max", "decimals"].map((k) => k in a), [false, false, false]);
        assert.equal(a.fallback, 0);
        setValue(s.win, amountSel(), "fixed", ["change"]);
        await settle();
        assert.deepEqual(["source", "source_id", "fallback"].map((k) => k in s.E.feedDialog.work.actions[0]), [false, false, false]);
    }
    s.E.closeFeedDialog();
    // W10: a number option clamps and the box shows the kept value
    let kept;
    const box = s.E.feedOptionControl({ key: "seconds", type: "number", min: 0.1, max: 600, default: 5 }, 5, (v) => { kept = v; }, null);
    setValue(s.win, box, "0", ["change"]);
    assert.equal(kept, 0.1);
    assert.equal(box.value, "0.1");
});

/* ------------------------------------------------------------------ U3 tabs */

test("U3: browsing Source tabs keeps the events and alert kinds; picking in the new tab or saving drops them", async () => {
    const s = await boot({ streamdeck_options: { description: "", actions: { k1: { name: "Logo", description: "", event: "zz_k1", default_data: {} } } } });
    const t = await textRule(s, { source: { kind: "event", events: ["next_alert"] }, filters: { alert_types: ["bit"] } });
    s.E.openFeedDialog(t, "feed1");
    const w = s.E.feedDialog.work;
    const tab = (id) => { dlg(s).querySelector('.ss-fd__tab[data-tab="' + id + '"]').click(); };
    tab("value");
    await settle();
    tab("streamdeck");
    await settle();
    tab("event");
    await settle();
    assert.deepEqual([plain(w.source.events), plain(w.filters.alert_types)], [["next_alert"], ["bit"]]);
    assert.match(step(s, "source").textContent, /Alert · Bits ✓/);
    // picking a key in the Stream Deck tab drops the alert kinds
    tab("streamdeck");
    await settle();
    fdMain(s).querySelector('.ss-fd__card[data-sdkey="k1"]').click();
    await settle();
    assert.deepEqual(plain(w.filters.alert_types), []);
    // saving a rule left on another tab doesn't keep hidden kinds either
    s.E.closeFeedDialog();
    s.E.openFeedDialog(t, "feed1");
    tab("streamdeck");
    await settle();
    fd(s, "save").click();
    await settle();
    const saved = s.E.elementByIdFromModel(t.id).data_feed[0];
    assert.equal(saved.source.kind, "streamdeck");
    assert.deepEqual(plain(saved.filters.alert_types), []);
});

/* ------------------------------------------------------------------ runtime follow-ups */

test("Catalog plumbing list, hidden queue id source, template summary and the test's event name", async () => {
    const s = await boot({ streamdeck_options: { description: "", actions: { k1: { name: "Logo", description: "", event: "zz_k1", default_data: {} } } } });
    // the catalog's plumbing_fields and payload rows tagged plumbing are hidden too
    s.E.state.catalog.plumbing_fields = ["gift_qty"];
    const feed = s.E.normalizeFeed({ source: { kind: "event", events: ["next_alert"] } });
    const keys = s.E.feedPayloadFields(feed).map((f) => f.key);
    assert.ok(!keys.includes("gift_qty") && keys.includes("amount"));
    assert.equal(s.E.feedIsPlumbingField("message", { key: "message", plumbing: true }), true);
    assert.equal("gift_qty" in s.E.feedSampleData([{ key: "gift_qty", type: "number" }, { key: "amount", type: "number" }]), false);
    assert.deepEqual(plain(s.E.feedFieldRows([{ key: "gift_qty" }, { key: "amount", label: "Amount" }]).map((r) => r.id)), ["amount"]);
    // the alert queue id isn't a live value to pick, unless a rule already uses it
    const ids = (sel) => sel.querySelectorAll("option").map((o) => o.value);
    assert.ok(!ids(s.E.buildDataSourceSelect("", () => {}, {})).includes("alert.queue_seq"));
    assert.ok(ids(s.E.buildDataSourceSelect("", () => {}, {})).includes("alert.username"));
    assert.ok(ids(s.E.buildDataSourceSelect("alert.queue_seq", () => {}, {})).includes("alert.queue_seq"));
    // R8: another template with no output picked
    assert.equal(s.E.feedSourceSummary(s.E.normalizeFeed({ source: { kind: "template_output", template_output: { template: "chat_box" } } })),
        "Chat box – pick an output");
    // R1: the checks hear which event the test event stands for
    const N = (src, payload) => s.E.feedTestEventName(s.E.normalizeFeed({ source: src }), payload || {});
    assert.equal(N({ kind: "event", events: ["poll_state"] }), "poll_state");
    assert.equal(N({ kind: "event", events: ["giveaway_winner", "next_alert"] }, { alert_type: "raid" }), "next_alert");
    assert.equal(N({ kind: "event", events: ["giveaway_winner", "next_alert"] }, { username: "a" }), "giveaway_winner");
    assert.equal(N({ kind: "twitch_api" }), "twitch-api-response");
    assert.equal(N({ kind: "template_output", template_output: { template: "x", event: "y" } }), "template_output");
    assert.equal(N({ kind: "streamdeck", streamdeck_action: "k1" }), "zz_k1");
    const SFC = s.win.SporeFeedCore;
    const seen = [];
    const report = SFC.filterReport, passes = SFC.filterPasses;
    SFC.filterReport = function (f, p, ev) { seen.push(["report", ev]); return report.apply(this, arguments); };
    SFC.filterPasses = function (f, p, st, ev) { seen.push(["passes", ev]); return passes.apply(this, arguments); };
    try {
        const t = await textRule(s, { source: { kind: "event", events: ["poll_state"] } });
        s.E.openFeedDialog(t, "feed1");
        assert.ok(seen.some((x) => x[0] === "report" && x[1] === "poll_state"), JSON.stringify(seen));
        assert.ok(seen.some((x) => x[0] === "passes" && x[1] === "poll_state"), JSON.stringify(seen));
    } finally {
        SFC.filterReport = report;
        SFC.filterPasses = passes;
    }
});
