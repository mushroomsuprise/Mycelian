// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/spore_studio/editor.js: recipes after the Rules merge QA round 2 ("recipes"
// bundle). Rules that would fight a recipe (a live value re-reading on alerts too, every one of
// them), one "Switch off …?" path for the list's recipe menu and the window's recipe chips, Escape
// backing out, the Replace confirm's safe focus and when it asks, names for rules built from old
// wiring, and one wording for alert rule cards.

import test from "node:test";
import assert from "node:assert/strict";
import { plain, settle } from "./helpers/env.mjs";
import { bootEditor, blankModel, buttonByText } from "./helpers/editor_env.mjs";

async function blank(extra = {}) {
    return bootEditor({ template: "zz", models: { zz: blankModel("zz", extra) } });
}
const overlays = (s) => s.doc.querySelectorAll(".ss-create-overlay");
const lastBox = (s) => { const b = overlays(s); return b[b.length - 1]; };
const confirmBox = (s) => overlays(s).filter((o) => !o.querySelector(".ss-fd")).pop() || null;
const fdMain = (s) => s.doc.querySelector(".ss-fd .ss-fd__main");
const chip = (s, id) => fdMain(s).querySelector('.ss-chip-btn--recipe[data-recipe="' + id + '"]');
const esc = (s) => s.doc.body.dispatchEvent(new s.win.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
const bhost = (s) => s.$("#ss-bindings-host");
const feedRule = (id, events, target, more = {}) => Object.assign({
    id, v: 2, enabled: true, label: "", source: { kind: "event", events },
    filters: { alert_types: [] }, value: { number: "", text: "" }, actions: [{ target, options: {} }], timing: { delay_ms: 0 },
}, more);
const recipeOf = (s, el, id) => s.E.ruleRecipesFor(el).find((r) => r.id === id);

/* ------------------------------------------------------------------ V-usability-1 */

test("V-usability-1: a Data display's live-value starting rule fights “Latest follower”; switching it off on save", async () => {
    const s = await blank();
    const d = await s.add("data_display");
    const starting = d.data_feed[0];
    assert.equal(starting.label, "Latest alert's name");
    assert.equal(starting.source.kind, "value");
    const follower = recipeOf(s, d, "last_follower");
    assert.deepEqual(plain(s.E.ruleRecipeTwins(d, follower).map((f) => f.id)), [starting.id], "it re-reads on every alert");
    s.E.startRuleFromRecipe(d, follower);
    await settle();
    const box = confirmBox(s);
    assert.equal(box.querySelector(".ss-modal__title").textContent, "Switch off “Latest alert's name”?");
    assert.match(box.textContent, /“Latest alert's name” also does “Show this value” on every alert \(it reads its live value again\), so it would write over what “Latest follower” shows\./);
    buttonByText(box, "Switch it off").click();
    await settle();
    assert.ok(s.E.feedDialog && s.E.feedDialog.isNew);
    s.E.saveFeedDialog();
    const now = s.E.selectedElement();
    assert.deepEqual(plain(now.data_feed.map((f) => [f.label, f.enabled])), [["Latest alert's name", false], ["Latest follower", true]]);

    // A live value read from one kind of alert only fights the recipes for that kind.
    now.data_feed[0].enabled = true;
    now.data_feed[0].source.value.alert_type_filter = "raid";
    assert.deepEqual(plain(s.E.ruleRecipeTwins(now, follower).map((f) => f.id)), ["feed2"], "only the follower rule just added");
    assert.deepEqual(plain(s.E.ruleRecipeTwins(now, recipeOf(s, now, "last_raid")).map((f) => f.id)), [starting.id]);
    // One that never re-reads on alerts, or a different target, doesn't fight.
    now.data_feed[0].source.value.alert_type_filter = "any";
    now.data_feed[0].source.refresh_on = [];
    now.data_feed[1].enabled = false;
    assert.deepEqual(plain(s.E.ruleRecipeTwins(now, follower)), []);
});

/* ------------------------------------------------------------------ VW-2 */

test("VW-2: every rule that fights a recipe is found and switched off, from the list and from a chip in the window", async () => {
    const s = await blank();
    const list = await s.add("list");
    list.data_feed.push(feedRule("feed9", ["next_alert", "instant_alert"], "list_add", { label: "Any alert, a row" }));
    list.data_feed.push(feedRule("feed10", ["next_alert"], "list_add", { label: "Subs", filters: { alert_types: ["sub"] } }));
    s.E.pushHistory();
    s.select(list.id);
    const followers = recipeOf(s, list, "recent_followers");
    assert.deepEqual(plain(s.E.ruleRecipeTwins(list, followers).map((f) => f.label)), ["Every alert adds a row", "Any alert, a row"]);
    // The rule being edited isn't its own twin; a rule only on other alert kinds ("Subs") never is.
    assert.deepEqual(plain(s.E.ruleRecipeTwins(list, followers, "feed9").map((f) => f.label)), ["Every alert adds a row"]);
    // A recipe for every alert fights a rule for some of them too (subs would get two rows).
    const anyAlert = { label: "Any", feed: { source: { kind: "event", events: ["next_alert"] }, filters: { alert_types: [] }, actions: [{ target: "list_add" }] } };
    assert.deepEqual(plain(s.E.ruleRecipeTwins(list, anyAlert).map((f) => f.label)), ["Every alert adds a row", "Any alert, a row", "Subs"]);
    // The list's recipe menu asks about both at once.
    s.E.startRuleFromRecipe(list, followers);
    await settle();
    let box = confirmBox(s);
    assert.equal(box.querySelector(".ss-modal__title").textContent, "Switch off 2 rules?");
    assert.match(box.textContent, /“Every alert adds a row” and “Any alert, a row” also do “Add a row” on events “Recent followers” reacts to, so with all of them on, those events would do it more than once\./);
    buttonByText(box, "Switch them off").click();
    await settle();
    s.E.saveFeedDialog();
    const el = () => s.E.state.model.elements.find((e) => e.id === list.id);
    assert.deepEqual(plain(el().data_feed.map((f) => f.enabled)), [false, false, true, true]);
    s.E.undo();
    assert.deepEqual(plain(el().data_feed.map((f) => f.enabled)), [true, true, true], "one undo step");

    // + New rule, then the chip: the same question (VW-2), and the same result on save.
    s.E.openFeedDialog(el(), null);
    chip(s, "recent_followers").focus();
    chip(s, "recent_followers").click();
    await settle();
    box = confirmBox(s);
    assert.ok(box, "the chip asks too");
    assert.equal(box.querySelector(".ss-modal__title").textContent, "Switch off 2 rules?");
    assert.deepEqual(plain(s.E.feedDialog.work.actions), [], "nothing applied while asking");
    buttonByText(box, "Switch them off").click();
    await settle();
    assert.equal(s.E.feedDialog.work.label, "Recent followers");
    // Swapping to another recipe and back doesn't ask again in this window.
    chip(s, "recent_cheers").click();
    await settle();
    assert.equal(confirmBox(s), null, "the same two rules: already answered");
    assert.equal(s.E.feedDialog.work.label, "Recent cheers");
    chip(s, "recent_followers").click();
    await settle();
    assert.equal(confirmBox(s), null, "already answered");
    s.E.saveFeedDialog();
    assert.deepEqual(plain(el().data_feed.map((f) => f.enabled)), [false, false, true, true]);
    s.E.undo();

    // Keep all: the recipe is used and the others stay on.
    s.E.openFeedDialog(el(), null);
    chip(s, "recent_followers").click();
    await settle();
    buttonByText(confirmBox(s), "Keep all").click();
    await settle();
    assert.equal(s.E.feedDialog.work.label, "Recent followers");
    s.E.saveFeedDialog();
    assert.deepEqual(plain(el().data_feed.map((f) => f.enabled)), [true, true, true, true]);
});

/* ------------------------------------------------------------------ VList-2 / VW-2 Escape */

test("VList-2: Escape on “Switch off …?” backs out: no window opens and focus returns to what opened it", async () => {
    const s = await blank();
    const list = await s.add("list");
    s.select(list.id);
    // From the Start from a recipe… menu.
    const btn = bhost(s).querySelector(".ss-rules__presets-btn");
    btn.focus();
    btn.click();
    s.$$(".ss-menu .ss-menu__item").find((b) => b.querySelector(".ss-menu__label").textContent === "Recent followers").click();
    await settle();
    assert.ok(confirmBox(s));
    s.clock.tick(50);
    esc(s);
    await settle();
    assert.equal(s.E.feedDialog, null, "no rule window");
    assert.equal(confirmBox(s), null);
    assert.equal(s.doc.activeElement, bhost(s).querySelector(".ss-rules__presets-btn"), "focus back on Start from a recipe…");
    assert.equal(s.E.selectedElement().data_feed.length, 1, "nothing added");

    // From a chip in the window: the recipe isn't applied and focus goes back to the chip.
    s.E.openFeedDialog(s.E.selectedElement(), null);
    const c = chip(s, "recent_followers");
    c.focus();
    c.click();
    await settle();
    esc(s);
    await settle();
    assert.ok(s.E.feedDialog, "the window stays open");
    assert.deepEqual(plain(s.E.feedDialog.work.actions), []);
    assert.equal(s.doc.activeElement && s.doc.activeElement.getAttribute("data-recipe"), "recent_followers");
    // and it can be picked again (the window isn't stuck waiting for an answer)
    chip(s, "recent_followers").click();
    await settle();
    assert.ok(confirmBox(s), "asks again");
});

/* ------------------------------------------------------------------ VW-9 / V-usability-5 */

test("VW-9: the Replace confirm opens on Keep my rule and Escape keeps the rule", async () => {
    const s = await blank();
    const t = await s.add("text");
    t.data_feed = [feedRule("feed1", ["poll_state"], "hide", { label: "Mine" })];
    s.E.openFeedDialog(t, "feed1");
    const c = fdMain(s).querySelector(".ss-chip-btn--recipe");
    c.focus();
    c.click();
    await settle();
    s.clock.tick(50);
    const box = confirmBox(s);
    assert.match(box.querySelector(".ss-modal__title").textContent, /^Replace this rule's setup with/);
    assert.equal(s.doc.activeElement && s.doc.activeElement.textContent, "Keep my rule", "the safe answer has focus");
    esc(s);
    await settle();
    assert.equal(confirmBox(s), null);
    assert.deepEqual(plain(s.E.feedDialog.work.actions.map((a) => a.target)), ["hide"], "nothing replaced");
    assert.equal(s.doc.activeElement, c, "focus back on the chip");
});

test("V-usability-5: a recipe chip asks only when the setup changed since the last recipe (a typed name isn't a change)", async () => {
    const s = await blank();
    const img = await s.add("image");
    img.data_feed = [];
    s.select(img.id);
    s.E.startRuleFromRecipe(img, recipeOf(s, img, "shake_cheer"));
    await settle();
    const before = overlays(s).length;
    chip(s, "show_sub").click();
    await settle();
    assert.equal(overlays(s).length, before, "untouched recipe: no question");
    assert.equal(s.E.feedDialog.work.label, "Show on sub");
    chip(s, "shake_cheer").click();
    await settle();
    assert.equal(overlays(s).length, before, "still untouched after a swap: no question (it asked here before)");
    assert.equal(s.E.feedDialog.work.label, "Shake on cheer");
    // A typed name is kept by a recipe, so it doesn't count.
    s.E.feedDialog.work.label = "My shake";
    chip(s, "show_sub").click();
    await settle();
    assert.equal(overlays(s).length, before);
    assert.equal(s.E.feedDialog.work.label, "My shake");
    // A real change asks.
    s.E.feedDialog.work.filters.cooldown_ms = 5000;
    chip(s, "shake_cheer").click();
    await settle();
    assert.equal(overlays(s).length, before + 1);
    assert.match(confirmBox(s).textContent, /Replace this rule's setup/);
    buttonByText(confirmBox(s), "Replace").click();
    await settle();
    assert.equal(s.E.feedDialog.work.filters.cooldown_ms, 0);
    // An existing rule is the user's own: it always asks.
    s.E.saveFeedDialog();
    const id = s.E.selectedElement().data_feed[0].id;
    s.E.openFeedDialog(s.E.selectedElement(), id);
    chip(s, "show_sub").click();
    await settle();
    assert.ok(confirmBox(s));
});

/* ------------------------------------------------------------------ U19 */

test("U19: the Start from a recipe… menu shows each recipe's one-line description", async () => {
    const s = await blank();
    const list = await s.add("list");
    s.select(list.id);
    bhost(s).querySelector(".ss-rules__presets-btn").click();
    const items = s.$$(".ss-menu .ss-menu__item");
    assert.ok(items.length > 1);
    items.forEach((b) => {
        const desc = b.querySelector(".ss-menu__desc");
        assert.ok(desc && desc.textContent.length > 5, b.textContent);
        assert.equal(b.title, "");
    });
});

/* ------------------------------------------------------------------ VList-6 / card wording */

test("VList-6: rules built from old wiring get readable names", async () => {
    const s = await blank();
    const M = (el) => plain(s.E.migrateLegacyFeeds(el).map((f) => f.label));
    assert.deepEqual(M({ id: "l", type: "list", props: {} }), ["Every alert adds a row"]);
    assert.deepEqual(M({ id: "l", type: "list", props: { alert_type: "follow" } }), ["On follow: add a row"]);
    assert.deepEqual(M({ id: "l", type: "list", props: { source: "giveaway" } }), ["On giveaway entry and more: add a row"]);
    assert.deepEqual(M({ id: "w", type: "wheel", props: { source: "giveaway" } }), ["On giveaway winner: spin the wheel"]);
    assert.deepEqual(M({ id: "p", type: "poll" }), ["Show the poll"]);
    const t = M({ id: "t", type: "text", text_mode: "data_display", data_display: { source: { kind: "data_source", source: "alert.username" } } });
    assert.equal(t.length, 1);
    assert.match(t[0], /^From a live value: /);
    assert.equal(s.E.ruleAutoLabel("list", { actions: [], source: { kind: "event", events: [] } }), "");
});

test("one wording for alert rule cards: a rule on both alerts reads like one on the alert the overlay gets", async () => {
    const s = await blank({ alert_system: "instant" });
    const both = s.E.normalizeFeed(feedRule("a", ["next_alert", "instant_alert"], "show"));
    const instant = s.E.normalizeFeed(feedRule("b", ["instant_alert"], "show"));
    const queued = s.E.normalizeFeed(feedRule("c", ["next_alert"], "show"));
    assert.equal(s.E.feedSourceSub(both), "As soon as an alert arrives");
    assert.equal(s.E.feedSourceSub(instant), "As soon as an alert arrives");
    s.E.state.model.alert_system = "queue";
    assert.equal(s.E.feedSourceSub(both), "When an alert plays (its turn in the queue)");
    assert.equal(s.E.feedSourceSub(queued), "When an alert plays (its turn in the queue)");
    assert.equal(s.E.feedSourceSub(instant), "As soon as an alert arrives");
});

test("V-usability-9: Wiggle at random has a How long setting; 0 (migrated rules) says it stays", async () => {
    const s = await blank();
    const t = await s.add("text");
    const target = s.E.findFeedTarget("text", "transform_jitter");
    const opt = target.options.find((o) => o.key === "duration_ms");
    assert.equal(opt.default, 600);
    assert.equal(s.E.feedOptionLabel(opt), "Wiggles for (seconds)");
    assert.equal(s.E.feedActionText(t, { target: "transform_jitter", options: { rotate_range: 10, translate_range: 0, duration_ms: 0 } }, 0),
        "Wiggle at random (turn ±10°, stays where it lands)");
    assert.equal(s.E.feedActionText(t, { target: "transform_jitter", options: { rotate_range: 10, translate_range: 0 } }, 0),
        "Wiggle at random (turn ±10°)");
});
