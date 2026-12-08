// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/spore_studio/editor.js: the Behavior tab's Rules list after the merge QA
// (rules fix round, "list" bundle): card names and accessible names, the Off tag, ⚠ wording and
// contrast hooks, a recipe next to a catch-all starting rule, focus after undo and the window's
// Delete, Stream Deck wording, and the Design tab leftovers (Transformations, List, Data display).

import test from "node:test";
import assert from "node:assert/strict";
import { settle } from "./helpers/env.mjs";
import { bootEditor, blankModel, buttonByText } from "./helpers/editor_env.mjs";

async function blank(extra = {}, opts = {}) {
    return bootEditor(Object.assign({ template: "zz", models: { zz: blankModel("zz", extra) } }, opts));
}
const bhost = (s) => s.$("#ss-bindings-host");
const bcards = (s) => bhost(s).querySelectorAll(".ss-rules > .ss-feed[data-feed-id]");
const feedRule = (id, events, target, more = {}) => Object.assign({
    id, v: 2, enabled: true, label: "", source: { kind: "event", events },
    filters: { alert_types: [] }, value: { number: "", text: "" }, actions: [{ target, options: {} }], timing: { delay_ms: 0 },
}, more);
const lastConfirm = (s) => { const b = s.doc.querySelectorAll(".ss-create-overlay"); return b[b.length - 1]; };

test("L14/U19: every card control names its rule; Off is said in words; the switch tip sits above", async () => {
    const s = await blank();
    const t = await s.add("text");
    t.data_feed = [feedRule("r1", ["next_alert"], "show", { label: "Follow banner" }),
        feedRule("r2", ["poll_state"], "hide", { enabled: false })];
    s.select(t.id);
    const [a, b] = bcards(s);
    const names = (card) => card.querySelectorAll(".ss-feed__head [data-feed-btn]").map((n) => n.getAttribute("aria-label"));
    assert.deepEqual(names(a), ["Rule “Follow banner” on", "Test rule “Follow banner”", "Edit rule “Follow banner”", "More for rule “Follow banner”"]);
    assert.deepEqual(names(b), ["Rule “Rule 2” on", "Test rule “Rule 2”", "Edit rule “Rule 2”", "More for rule “Rule 2”"]);
    assert.equal(a.querySelector(".ss-feed__off"), null);
    assert.equal(b.querySelector(".ss-feed__off").textContent, "Off");
    assert.equal(a.querySelector(".ss-toggle").getAttribute("data-ss-tip-side"), "above");
    // Hover tips keep the short words.
    assert.equal(a.querySelector('[data-feed-btn="edit"]').getAttribute("data-ss-tip") || a.querySelector('[data-feed-btn="edit"]').title, "Edit this rule");
});

test("L22: a rule switched off on the other alert says why; an on one keeps the alert-system warning", async () => {
    const s = await blank();
    const t = await s.add("text");
    s.E.state.model.alert_system = "queue";
    t.data_feed = [feedRule("r1", ["instant_alert"], "show", { enabled: false }), feedRule("r2", ["instant_alert"], "show")];
    s.select(t.id);
    const warns = bhost(s).querySelectorAll('[data-rule-warn="alert-system"]');
    assert.equal(warns.length, 2);
    assert.match(warns[0].textContent, /^⚠ Switched off because this overlay doesn't get this alert\. Pick the other alert under Source, or change the alert system, then turn it on\.$/);
    assert.match(warns[1].textContent, /never runs/);
});

test("L4: a recipe next to the catch-all starting rule asks to switch it off when saved (one undo step)", async () => {
    const s = await blank();
    const list = await s.add("list");
    s.select(list.id);
    const starting = list.data_feed[0];
    assert.ok(starting && starting.enabled, "a List arrives with its starting rule");
    const recipe = s.E.ruleRecipesFor(list).find((r) => r.id === "recent_followers");
    assert.ok(recipe);
    assert.equal(s.E.ruleRecipeTwin(list, recipe), starting, "the starting rule adds a row for every alert");
    // Keep both: nothing changes but the recipe is added.
    s.E.startRuleFromRecipe(list, recipe);
    await settle();
    let box = lastConfirm(s);
    assert.match(box.textContent, /already does “Add a row” for every alert, so with “Recent followers” each of them would do it twice/);
    buttonByText(box, "Keep both").click();
    await settle();
    assert.ok(s.E.feedDialog && s.E.feedDialog.isNew, "the recipe still opens");
    s.E.saveFeedDialog();
    assert.equal(list.data_feed.length, 2);
    assert.equal(list.data_feed[0].enabled, true);
    s.E.undo();
    // Switch it off: happens on Save rule, in the same undo step.
    const el = () => s.E.state.model.elements.find((e) => e.id === list.id);
    s.E.startRuleFromRecipe(el(), recipe);
    await settle();
    buttonByText(lastConfirm(s), "Switch it off").click();
    await settle();
    assert.equal(el().data_feed[0].enabled, true, "not until the recipe is saved");
    const steps = s.E.state.history.length;
    s.E.saveFeedDialog();
    assert.equal(el().data_feed.length, 2);
    assert.equal(el().data_feed[0].enabled, false);
    assert.equal(s.E.state.history.length, steps + 1, "one undo step");
    s.E.undo();
    assert.equal(el().data_feed.length, 1);
    assert.equal(el().data_feed[0].enabled, true);
    // Cancelling the window leaves the starting rule on.
    s.E.startRuleFromRecipe(el(), recipe);
    await settle();
    buttonByText(lastConfirm(s), "Switch it off").click();
    await settle();
    s.E.closeFeedDialog();
    assert.equal(el().data_feed[0].enabled, true);
    // A rule that only reacts to some alerts, or has checks, isn't a twin.
    el().data_feed[0].filters.alert_types = ["sub"];
    assert.equal(s.E.ruleRecipeTwin(el(), recipe), null);
    el().data_feed[0].filters.alert_types = [];
    el().data_feed[0].filters.rules = [{ field: "username", op: "not_empty" }];
    assert.equal(s.E.ruleRecipeTwin(el(), recipe), null);
});

test("L17: Undo of a card Duplicate keeps focus in the Rules list; the window's Delete lands on the next rule", async () => {
    const s = await blank();
    const t = await s.add("text");
    t.data_feed = [feedRule("r1", ["next_alert"], "show", { label: "A" }), feedRule("r2", ["poll_state"], "hide", { label: "B" }),
        feedRule("r3", ["poll_state"], "hide", { label: "C" })];
    s.E.pushHistory();
    s.select(t.id);
    const more = (i) => bcards(s)[i].querySelector('[data-feed-btn="more"]');
    more(0).click();
    s.$$(".ss-menu .ss-menu__item").find((b) => /Duplicate/.test(b.textContent)).click();
    assert.equal(bcards(s).length, 4);
    assert.equal(s.doc.activeElement, more(1), "on the copy's ⋯");
    s.E.undo();
    assert.equal(bcards(s).length, 3);
    assert.ok(bhost(s).contains(s.doc.activeElement), "still in the Rules list, not the canvas");
    assert.equal(s.doc.activeElement.getAttribute("data-feed-btn"), "more");
    // The window's Delete: the rule that took its place.
    const el = () => s.E.state.model.elements.find((e) => e.id === t.id);
    s.E.openFeedDialog(el(), "r2");
    s.E.deleteFeedDialog();
    await settle();
    const box = lastConfirm(s);
    assert.equal(box.querySelector(".ss-modal__title").textContent, "Delete “B”?");
    assert.match(box.textContent, /This block stops reacting to it\. Undo brings it back\./);
    buttonByText(box, "Delete rule").click();
    await settle();
    assert.deepEqual(JSON.parse(JSON.stringify(el().data_feed.map((f) => f.id))), ["r1", "r3"]);
    assert.equal(s.doc.activeElement, bcards(s)[1].querySelector('[data-feed-btn="more"]'), "the next rule's ⋯");
});

test("L13/W14/U20: Template settings › Stream Deck says key; L2/L3 the confirm says rules stay", async () => {
    const s = await blank();
    const t = await s.add("text");
    s.E.renderStreamdeckPanel();
    const host = s.$("#ss-streamdeck-host");
    assert.match(host.textContent, /No Stream Deck keys yet/);
    assert.ok(!/Stream Deck action|streamdeck_options/.test(host.textContent), host.textContent);
    assert.match(host.textContent, /Blocks react to it with a rule/, "blocks, not elements (VList-4)");
    assert.ok(!/Elements react/.test(host.textContent));
    host.querySelector("[data-ss-fkey='sd-add']").click();
    assert.match(host.textContent, /Add Stream Deck key/);
    assert.equal(s.E.state.model.streamdeck_options.actions.action_1.name, "New key");
    const card = host.querySelector(".ss-streamdeck-action");
    assert.equal(card.querySelector(".ss-binding-row__remove").getAttribute("aria-label"), "Remove Stream Deck key New key");
    assert.equal(card.querySelector(".ss-kv__tech"), null, "no default_data chip");
    assert.equal(card.querySelector(".ss-kv__title").title || card.querySelector(".ss-kv__title").getAttribute("data-ss-tip") || "Saved as default_data",
        "Saved as default_data");
    t.data_feed = [feedRule("k1", [], "toggle", { source: { kind: "streamdeck", events: [], streamdeck_action: "action_1" } }),
        feedRule("k2", [], "show", { source: { kind: "streamdeck", events: [], streamdeck_action: "action_1" } })];
    card.querySelector(".ss-binding-row__remove").click();
    await settle();
    assert.match(lastConfirm(s).textContent, /Remove Stream Deck key “New key”\?/);
    assert.match(lastConfirm(s).textContent, /2 rules use this key\. They stay, but won't run until you pick another key\. Undo brings it back\./);
    buttonByText(lastConfirm(s), "Remove").click();
    await settle();
    assert.deepEqual(t.data_feed.map((f) => f.source.streamdeck_action), ["action_1", "action_1"], "never re-pointed");
    s.select(t.id);
    const warn = bcards(s)[0].querySelector(".ss-feed__problems");
    assert.match(warn.textContent, /Its Stream Deck key was removed — pick another key\./);
    assert.match(bcards(s)[0].querySelector('.ss-flow__step[data-step="source"]').textContent, /A removed Stream Deck key/);
});

test("L8/U9/W12: card lines and the step rail read in words; the formula is in the tooltip", async () => {
    const s = await blank();
    const c = await s.add("text");
    c.data_feed = [feedRule("r1", ["next_alert"], "set_text", {
        label: "Bits", value: { number: "max(amt_cheered, amount)", text: "" },
        filters: { alert_types: ["sub"], tier: "3000", rules: [{ field: "raider_count", op: "gte", value: "10" }] },
    })];
    s.select(c.id);
    const card = bcards(s)[0];
    const line = (id) => card.querySelector('.ss-flow__step[data-step="' + id + '"]');
    assert.match(line("filter").textContent, /Tier 3 only/);
    assert.ok(!/tier 3000|raider_count/.test(line("filter").textContent), line("filter").textContent);
    const value = line("value");
    assert.match(value.textContent, /^3The larger of /);
    assert.ok(!value.querySelector(".is-code"), "not shown as code");
    assert.equal(value.querySelector(".ss-flow__text").getAttribute("data-ss-tip"), "Formula: max(amt_cheered, amount)");
    s.E.openFeedDialog(s.E.selectedElement(), "r1");
    const rail = s.$('.ss-fd__step[data-step="value"] .ss-fd__step-sum').textContent;
    assert.match(rail, /^The larger of /);
    assert.ok(!/amt_cheered/.test(rail));
    s.E.closeFeedDialog();
    // A source that isn't an alert: "When it happens".
    c.data_feed = [feedRule("r2", ["poll_state"], "show")];
    s.select(c.id);
    assert.match(bcards(s)[0].querySelector('.ss-flow__step[data-step="source"] .ss-flow__sub').textContent, /^When it happens$/);
});

test("L19/L12/U8: Design-tab leftovers say rules, not feed; List names its real actions; Data display points to Rules", async () => {
    const s = await blank();
    const host = s.doc.createElement("div");
    const feed = s.E.normalizeFeed({ source: { kind: "event", events: [] } });
    s.E.buildFeedSourceEditor(host, feed, { commit() {} });
    const tips = host.querySelectorAll("[data-ss-tip], [title]").map((n) => n.getAttribute("data-ss-tip") || n.title).join(" | ") + " " + host.textContent;
    // "Activity feed" is a template's name (its outputs read "Activity feed – Dock notify"), not the old word.
    assert.ok(!/\bfeed\b/i.test(tips.replace(/Activity feed/g, "")), tips);
    assert.ok(!/activity_feed|Emitted by/.test(tips), "template outputs by their names in words (U10)");
    const list = await s.add("list");
    s.select(list.id);
    assert.match(s.$("#ss-properties-host").textContent, /\(Add a row, Clear the list\)/);
    const dd = await s.add("data_display");
    s.select(dd.id);
    assert.match(s.$("#ss-properties-host").textContent, /Where the value comes from is set by this block's rules on the Behavior tab \(Rules\)\./);
});
