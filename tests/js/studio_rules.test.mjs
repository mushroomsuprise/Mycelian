// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/spore_studio/studio_rules.js: plain-language rule summaries for the
// Behavior tab (window.SporeStudioRules), plus the rule cards renderBindings builds from them
// in editor.js (open/closed, on/off, duplicate, move, delete, presets).

import test from "node:test";
import assert from "node:assert/strict";
import { makeWindow, loadScript, plain, settle } from "./helpers/env.mjs";
import { bootEditor, blankModel, API, control, buttonByText, setValue } from "./helpers/editor_env.mjs";

function rulesApi() {
    const win = makeWindow();
    loadScript(win, "assets/default_assets/spore_studio/studio_rules.js", { expose: false });
    return win.SporeStudioRules;
}
const R = rulesApi();
const REG = { events: API.events.events, actions: API.events.actions };
const ctx = (extra = {}) => Object.assign({ registry: REG, streamdeckActions: {} }, extra);

/* Default arguments from the registry, as a new rule step would get them. */
function defaultArgs(action) {
    const out = {};
    (action.args || []).forEach((a) => { if (a.default != null && a.default !== "") { out[a.key] = a.default; } });
    return out;
}

/* ------------------------------------------------------------------ every registry entry */

test("every registry event has a plain-language label, title and sentence", () => {
    assert.ok(REG.events.length > 20, "the fixture lists the registry events");
    for (const ev of REG.events) {
        const label = R.eventLabel(ev.event, ctx());
        assert.ok(typeof label === "string" && label.trim(), "label for " + ev.event);
        assert.notEqual(label, ev.event, "not just the technical id: " + ev.event);
        const b = { event: ev.event, filter: {}, action: "show", args: {}, chain: [] };
        assert.ok(R.eventTitle(b, ctx()).trim(), "title for " + ev.event);
        const steps = R.steps(b, ctx());
        assert.equal(steps[0].kind, "when");
        assert.equal(steps[0].tech, ev.event, "technical id kept for the small print");
        assert.ok(steps[0].text.trim());
        assert.match(R.sentence(b, ctx()), /^When .+ → Do show this$/, ev.event);
    }
});

test("every registry action has a plain-language name and label, with and without arguments", () => {
    assert.ok(REG.actions.length > 10);
    for (const act of REG.actions) {
        const name = R.actionName(act.action, ctx());
        assert.ok(name.trim(), "picker name for " + act.action);
        assert.notEqual(name, act.action, "not just the technical id: " + act.action);
        for (const args of [{}, defaultArgs(act)]) {
            const label = R.actionLabel(act.action, args, ctx());
            assert.ok(typeof label === "string" && label.trim(), "label for " + act.action + " " + JSON.stringify(args));
            assert.ok(!/undefined|null|NaN|\[object/.test(label), "no raw values: " + label);
            const d = R.describeAction(act.action, args, ctx());
            assert.ok(!/undefined|null|NaN|\[object/.test(d.detail), "no raw values in detail: " + d.detail);
        }
        assert.ok(R.actionIcon(act.action), "icon for " + act.action);
        // As a chained step too.
        const b = { event: "next_alert", action: "show", chain: [{ delay_ms: 500, action: act.action, args: defaultArgs(act) }] };
        const then = R.steps(b, ctx()).find((s) => s.kind === "then");
        assert.ok(then && then.text.trim() && then.tech === act.action);
    }
});

test("unknown or missing events and actions still read as words", () => {
    assert.equal(R.eventLabel("", ctx()), "No event chosen yet");
    assert.equal(R.eventLabel("my_custom-event", ctx()), "My custom event");
    assert.equal(R.eventLabel("zz", { registry: { events: [{ event: "zz", label: "Zed happened" }] } }), "Zed happened");
    assert.equal(R.actionName("", ctx()), "Nothing chosen yet");
    assert.equal(R.actionLabel("", {}, ctx()), "Nothing chosen yet");
    assert.equal(R.actionLabel("do_thing", {}, ctx()), "Do thing");
    assert.equal(R.actionName("x", { registry: { actions: [{ action: "x", label: "Ex" }] } }), "Ex");
    assert.equal(R.actionLabel("show", null, null), "Show this");
    assert.ok(R.sentence(null, null).startsWith("When no event chosen yet"));
});

/* ------------------------------------------------------------------ wording */

test("alert rules read as the alert; filters read as 'only if'", () => {
    const b = { event: "instant_alert", filter: { alert_type: "sub", tier: "3000" }, action: "show_for",
        args: { seconds: 6, anim_in: "bounce", anim_out: "fade" }, chain: [] };
    assert.equal(R.eventTitle(b, ctx()), "Someone subscribes");
    assert.equal(R.filterSummary(b, ctx()), "only if Sub tier is 3000", "alert type is in the title, not repeated");
    assert.equal(R.sentence(b, ctx()), "When someone subscribes (only if Sub tier is 3000) → Do show this for 6 s");
    const step = R.steps(b, ctx())[1];
    assert.equal(step.detail, "bounce in · fade out");
    // An alert type without words stays a filter.
    const odd = { event: "next_alert", filter: { alert_type: "mystery", username: "bob" }, action: "show" };
    assert.equal(R.eventTitle(odd, ctx()), "An alert plays");
    assert.equal(R.filterSummary(odd, ctx()), "only if Alert type is mystery and Username is bob");
    assert.equal(R.filterSummary({ event: "next_alert", filter: { username: "" } }, ctx()), "");
    assert.equal(R.filterSummary({ event: "x", filter: { obj: { a: 1 } } }, ctx()), 'only if Obj is {"a":1}');
});

test("chained steps: waits, then-steps, and the one-line summary", () => {
    const b = { event: "giveaway_winner", action: "show", args: {}, chain: [
        { delay_ms: 0, action: "set_text", args: { from_payload: "winners" } },
        null,
        { delay_ms: 8000, action: "hide", args: {} },
        { delay_ms: 250, action: "flash_class", args: {} }] };
    const steps = R.steps(b, ctx());
    assert.deepEqual(plain(steps.map((s) => s.kind)), ["when", "do", "then", "wait", "then", "wait", "then"]);
    assert.deepEqual(plain(steps.map((s) => s.index)), [-1, -1, 0, 2, 2, 3, 3], "chain row index (malformed rows skipped)");
    assert.equal(steps[2].text, "Set text to the event’s winners");
    assert.equal(steps[3].text, "Wait 8 s");
    assert.equal(steps[3].tech, "8000 ms");
    assert.equal(steps[6].text, "Play the shake animation");
    assert.equal(R.sentence(b, ctx()),
        "When a giveaway winner is drawn → Do show this → Then set text to the event’s winners → Wait 8 s → Then hide this → Wait 0.25 s → Then play the shake animation");
    assert.equal(R.doSummary(b, ctx()), "Show this → set text to the event’s winners → Wait 8 s → hide this → Wait 0.25 s → play the shake animation");
});

test("Stream Deck and Twitch API rules", () => {
    const sd = { trigger: "streamdeck", streamdeck_action: "reset", event: "zz_reset", action: "toggle" };
    const c = ctx({ streamdeckActions: { reset: { name: "Reset", event: "zz_reset" } } });
    assert.equal(R.eventTitle(sd, c), "Stream Deck key “Reset”");
    assert.equal(R.steps(sd, c)[0].tech, "reset · zz_reset");
    assert.equal(R.steps(sd, c)[0].icon, "keypad");
    assert.equal(R.eventTitle({ trigger: "streamdeck", event: "" }, ctx()), "A Stream Deck key (none chosen yet)");
    assert.equal(R.eventTitle({ streamdeck_action: "reset", event: "zz_reset" }, c), "Stream Deck key “Reset”", "a known action id means Stream Deck");
    assert.equal(R.eventTitle(sd, ctx({ trigger: "registry" })), "Zz reset", "the editor's trigger wins");
    const tw = { event: "twitch-api-response", twitch_api: { endpoint: "https://api.twitch.tv/helix/users", method: "GET" },
        twitch_filters: [{ key: "success", value: "true" }, { key: "", value: "x" }, { key: "data", value: "" }], action: "set_text", args: { literal: "Hi" } };
    const when = R.steps(tw, ctx())[0];
    assert.equal(when.text, "The Twitch API answers");
    assert.equal(when.icon, "globe");
    assert.equal(when.detail, "GET https://api.twitch.tv/helix/users · only if success is true and data is present");
    assert.equal(R.steps(tw, ctx())[1].text, "Set text to “Hi”");
});

test("action wording covers arguments", () => {
    const L = (a, args) => R.actionLabel(a, args, ctx());
    const D = (a, args) => R.describeAction(a, args, ctx()).detail;
    assert.equal(L("show_for", {}), "Show this for 5 s");
    assert.equal(L("show_for", { seconds: 90 }), "Show this for 1 min 30 s");
    assert.equal(L("set_text", {}), "Set the text");
    assert.equal(L("set_text", { literal: "x".repeat(60) }).length < 60, true, "long text is shortened");
    assert.equal(L("set_image", { literal: "a.png" }), "Change the picture");
    assert.equal(D("set_image", { literal: "a.png" }), "“a.png”");
    assert.equal(L("set_visual_src", { from_payload: "gif_name" }), "Change the GIF or video to the event’s gif name");
    assert.equal(D("play_audio", { volume: 0.5, fade_in_ms: 1500 }), "volume 50% · fade in 1.5 s");
    assert.equal(D("set_transform", { translate_x: 5, rotate_deg: 15, scale: 1.2 }), "move 5, 0 px · turn 15° · size ×1.2");
    assert.equal(L("counter_adjust", { counter_id: "subs" }), "Add 1 to counter “subs”");
    assert.equal(L("counter_adjust", { counter_id: "subs", operation: "decrement", delta_value: 3 }), "Take 3 off counter “subs”");
    assert.equal(L("counter_adjust", { counter_id: "subs", operation: "set", delta_value: 0 }), "Set counter “subs” to 0");
    assert.equal(L("counter_adjust", { counter_id: "subs", operation: "reset" }), "Reset counter “subs”");
    assert.equal(L("counter_adjust", { counter_id: "s", delta_kind: "random_int", delta_min: 2, delta_max: 9 }), "Add a random amount (2–9) to counter “s”");
    assert.equal(L("counter_adjust", { counter_id: "s", delta_kind: "data_source", delta_source: "bits" }), "Add the live value of “bits” to counter “s”");
    assert.equal(R.actionLabel("counter_adjust", { counter_id: "s", delta_kind: "data_source", delta_source: "bits" },
        ctx({ sourceLabels: { bits: "Bits cheered" } })), "Add the live value of “Bits cheered” to counter “s”");
    // No counter picked reads as unfinished, not as working (BH9).
    assert.equal(L("counter_adjust", {}), "No counter chosen yet");
    assert.equal(D("counter_adjust", {}), "add 1");
    assert.equal(D("counter_adjust", { operation: "decrement", delta_value: 3 }), "take 3 away");
    assert.equal(D("counter_adjust", { operation: "reset" }), "reset");
    assert.equal(L("list_add", { text: "Hi" }), "Add “Hi” to the list");
    assert.equal(L("flash_class", { class_name: "myClass" }), "Play the myClass animation");
    assert.equal(R.formatSeconds(-1), "0 s");
    assert.equal(R.formatSeconds(0.25), "0.25 s");
    assert.equal(R.formatSeconds(120), "2 min");
    assert.equal(R.waitLabel("x"), "Wait 0 s");
    assert.equal(R.humanize("pollState"), "Poll state");
});

/* ------------------------------------------------------------------ presets */

test("presets build normal rules from registry events and actions", () => {
    const evs = new Set(REG.events.map((e) => e.event));
    const acts = new Set(REG.actions.map((a) => a.action));
    const text = R.presets({ alertEvent: "next_alert", elementType: "text", hasStreamdeck: true });
    assert.deepEqual(plain(text.map((p) => p.id)), ["show_follow", "show_sub", "show_cheer", "show_raid", "shake_cheer", "name_text", "streamdeck_toggle"]);
    for (const p of text) {
        assert.ok(p.label && p.description && p.icon);
        const b = plain(p.build());
        assert.ok(acts.has(b.action), p.id + " uses a registry action");
        if (b.trigger !== "streamdeck") { assert.ok(evs.has(b.event), p.id + " uses a registry event"); }
        assert.ok(Array.isArray(b.chain) && b.args && b.filter);
        assert.notEqual(p.build(), p.build(), "a fresh object each time");
    }
    assert.deepEqual(plain(text[0].build()), { event: "next_alert", filter: { alert_type: "follow" }, action: "show_for", args: { seconds: 5 }, chain: [] });
    const audio = R.presets({ alertEvent: "instant_alert", elementType: "audio" });
    assert.deepEqual(plain(audio.map((p) => p.id)), ["play_follow", "play_sub", "play_cheer", "play_raid"]);
    assert.deepEqual(plain(audio[1].build().filter.alert_type), ["sub", "resub", "giftsub"]);
    assert.deepEqual(plain(audio[2].build()), { event: "instant_alert", filter: { alert_type: "bit" }, action: "play_audio", args: {}, chain: [] });
    assert.equal(R.presets({ elementType: "image" }).length, 5);
    // L10: a Stream Deck key bursts confetti, plays sound or video, and shows/hides anything else.
    const keyIds = (type) => plain(R.presets({ elementType: type, hasStreamdeck: true }).filter((p) => p.build().trigger === "streamdeck")
        .map((p) => [p.id, p.build().action]));
    assert.deepEqual(keyIds("confetti"), [["streamdeck_confetti", "confetti_burst"]]);
    assert.deepEqual(keyIds("audio"), [["streamdeck_play", "play_audio"]]);
    assert.deepEqual(keyIds("video"), [["streamdeck_play", "play_audio"]]);
    assert.deepEqual(keyIds("image"), [["streamdeck_toggle", "toggle"]]);
    assert.equal(text.find((p) => p.id === "name_text").label, "Name of whoever triggered any alert");
    assert.equal(R.presets().length, 5);
});

/* ------------------------------------------------------------------ recipes */

test("recipes: the starter rules as ready-made rules (Source, Filter, Value, Action)", () => {
    const ids = (extra) => plain(R.recipes(extra).map((r) => r.id));
    assert.deepEqual(ids({ elementType: "text" }), ["show_follow", "show_sub", "show_cheer", "show_raid", "shake_cheer", "name_text"]);
    const text = plain(R.recipes({ elementType: "text" }));
    assert.deepEqual(text[1].feed, {
        label: "Show on sub", source: { kind: "event", events: ["instant_alert", "next_alert"] },
        filters: { alert_types: ["sub", "resub", "giftsub"], rules: [] }, value: { number: "", text: "" },
        actions: [{ target: "show_for", options: { seconds: 5 } }],
    }, "alert recipes listen to both alert events");
    assert.deepEqual(text[4].feed.actions, [{ target: "flash_class", options: { class_name: "sporeShake", duration_ms: 420 } }]);
    assert.deepEqual([text[5].feed.value.text, text[5].feed.filters.alert_types, text[5].feed.actions[0].target], ["{username}", [], "set_text"]);
    assert.ok(text.every((r) => r.label && r.description && r.icon), "chips have a name, a line and an icon");
    const counter = plain(R.recipes({ elementType: "counter", counterId: "subs" }));
    assert.deepEqual(counter[0].feed.actions, [{ target: "counter_increment", options: {}, amount: "fixed", fixed: 1 }]);
    assert.deepEqual(plain(R.recipes({ elementType: "list" })[0].feed.value), { number: "", text: "{username}" });
    assert.deepEqual(plain(R.recipes({ elementType: "audio" })[0].feed.actions[0].target), "play_media");
    assert.deepEqual(plain(R.recipes({ elementType: "timer" }).map((r) => r.feed.actions[0].target)).slice(0, 2), ["timer_start", "timer_reset"]);
    // Stream Deck: only with a key to start from.
    assert.ok(!ids({ elementType: "text" }).includes("streamdeck_toggle"));
    const sd = plain(R.recipes({ elementType: "text", streamdeckKey: "k1" }).pop());
    assert.deepEqual([sd.id, sd.feed.source, sd.feed.actions[0].target],
        ["streamdeck_toggle", { kind: "streamdeck", events: [], streamdeck_action: "k1" }, "toggle"]);
});

async function blank(extra = {}) {
    return bootEditor({ template: "zz", models: { zz: blankModel("zz", extra) } });
}
const host = (s) => s.$("#ss-bindings-host");
const cards = (s) => host(s).querySelectorAll(".ss-rules > .ss-feed[data-feed-id]");
const feedRule = (id, events, target, more = {}) => Object.assign({
    id, v: 2, enabled: true, label: "", source: { kind: "event", events },
    filters: { alert_types: [] }, value: { number: "", text: "" }, actions: [{ target, options: {} }], timing: { delay_ms: 0 },
}, more);

test("editor recipes: the catalog's recipes first, then starter rules that don't repeat them", async () => {
    const s = await blank();
    const c = await s.add("counter");
    const list = s.E.ruleRecipesFor(c);
    // Count follows / Count subs come from the catalog; the starter rules doing the same are left out.
    assert.deepEqual(plain(list.map((r) => r.id)), ["count_follows", "count_subs", "count_bits", "count_tips", "count_new_stream", "show_while_live", "show_in_scene", "show_timer", "show_follow", "show_sub", "show_cheer", "show_raid", "shake_cheer"]);
    assert.ok(list[0].description, "every recipe has a line under its name");
    assert.equal(list[0].icon, "hash");
    assert.ok(list.every((r) => r.description && r.icon));
    assert.equal(s.E.ruleRecipesOverlap({ feed: { filters: { alert_types: ["sub", "resub"] }, actions: [{ target: "counter_increment" }] } },
        { feed: { filters: { alert_type: "sub" }, actions: [{ target: "counter_increment" }] } }), true);
    assert.equal(s.E.ruleRecipesOverlap({ feed: { filters: { alert_types: [] }, actions: [{ target: "set_text" }] } },
        { feed: { filters: { alert_types: [] }, actions: [{ target: "set_text" }] } }), false, "no alert kind to compare: both stay");
    // Only recipes whose actions the block has.
    const conf = await s.add("confetti");
    assert.deepEqual(plain(s.E.ruleRecipesFor(conf).map((r) => r.feed.actions[0].target)).every((t) => t === "confetti_burst"), true);
    // A Stream Deck recipe points at a free key.
    s.E.state.model.streamdeck_options.actions = { k1: { name: "K1", event: "zz_k1" }, k2: { name: "K2", event: "zz_k2" } };
    c.data_feed = [{ id: "r1", source: { kind: "streamdeck", streamdeck_action: "k1" }, actions: [{ target: "toggle" }] }];
    const sd = s.E.ruleRecipesFor(c).find((r) => r.id === "streamdeck_toggle");
    assert.equal(sd.feed.source.streamdeck_action, "k2");
    // Confetti's key recipe bursts it (L10).
    assert.ok(s.E.ruleRecipesFor(conf).find((r) => r.id === "streamdeck_confetti"));
    // Widgets their own rule drives don't offer "Show on follow / sub" (L10).
    const poll = await s.add("poll");
    const pollIds = plain(s.E.ruleRecipesFor(poll).map((r) => r.id));
    assert.ok(!pollIds.includes("show_follow") && !pollIds.includes("show_sub"), pollIds.join());
    assert.ok(plain(s.E.ruleRecipesFor(c).map((r) => r.id)).includes("show_follow"), "a counter still offers them");
});

test("Visibility change refreshes the Behavior tab's starts-hidden note (BH5)", async () => {
    const s = await blank({ alert_system: "instant" });
    const t = await s.add("text");
    t.data_feed = [feedRule("r1", ["instant_alert"], "show_for")];
    s.E.renderBindings();
    s.E.renderProperties();
    assert.match(host(s).querySelector(".ss-rules__note").textContent, /starts hidden/);
    const sel = control(s.$("#ss-properties-host"), "On overlay load");
    assert.match(sel.options[0].textContent, /^Auto: hidden until a Show rule runs/);
    setValue(s.win, sel, "visible", ["change"]);
    assert.equal(t.start_hidden, false);
    assert.equal(host(s).querySelector(".ss-rules__note"), null);
});

test("rule cards keep their order and state through undo back to no rules and redo", async () => {
    const s = await blank();
    const t = await s.add("text");
    t.data_feed = [];
    s.E.pushHistory();
    s.E.renderBindings();
    for (const id of ["show_follow", "show_sub"]) {
        host(s).querySelector('.ss-rule-preset[data-recipe="' + id + '"]')
            ? host(s).querySelector('.ss-rule-preset[data-recipe="' + id + '"]').click()
            : s.E.startRuleFromRecipe(s.E.selectedElement(), s.E.ruleRecipesFor(s.E.selectedElement()).find((r) => r.id === id));
        s.E.saveFeedDialog();
    }
    const labels = () => cards(s).map((c) => c.querySelector(".ss-feed__title").textContent);
    assert.deepEqual(labels(), ["Show on follow", "Show on sub"]);
    s.E.undo();
    s.E.undo();
    assert.equal(cards(s).length, 0);
    assert.match(host(s).textContent, /No rules yet/);
    s.E.redo();
    assert.deepEqual(labels(), ["Show on follow"]);
    s.E.redo();
    assert.deepEqual(labels(), ["Show on follow", "Show on sub"]);
    assert.equal(host(s).querySelector(".ss-rules__count").textContent, "2 rules");
});

/* ------------------------------------------------------------------ QA fixes (behavior bundle) */

test("Show-for animations: Same as Motion tab, plain words without doubled 'out' (BH4, BH11)", () => {
    const D = (args, extra) => R.describeAction("show_for", args, ctx(extra)).detail;
    assert.equal(D({ anim_in: "slideIn", anim_out: "slideOut" }), "slide in · slide out");
    assert.equal(D({ anim_in: "scaleIn", anim_out: "none" }), "scale in · no exit animation");
    assert.equal(D({}), "entrance and exit from the Motion tab");
    assert.equal(D({ anim_in: "motion", anim_out: "motion" }, { motion: { anim_in: "bounce", anim_out: "none" } }),
        "Motion tab: bounce in · no exit animation");
    assert.equal(D({ anim_out: "fade" }, { motion: { anim_in: "zoom" } }), "zoom in (Motion tab) · fade out");
    const show = REG.actions.find((a) => a.action === "show_for");
    for (const key of ["anim_in", "anim_out"]) {
        const arg = show.args.find((a) => a.key === key);
        assert.equal(arg.default, "motion", "a new rule follows the Motion tab");
        const w = R.argWords("show_for", arg, {});
        for (const opt of arg.options) { assert.ok(w.options[opt], "plain words for " + opt); }
        assert.equal(w.options.motion, "Same as Motion tab");
    }
});

test("plain words for every action setting, event hint and option (BH7)", () => {
    for (const act of REG.actions) {
        assert.ok(R.actionHint(act.action, ctx()).trim(), "hint for " + act.action);
        assert.ok(!/data-spore|<img>|window\.|_max|sporeShake|Honors/.test(R.actionHint(act.action, ctx())), act.action);
        for (const arg of act.args || []) {
            const w = R.argWords(act.action, arg, {});
            assert.ok(w.label && !/_/.test(w.label), act.action + "." + arg.key + " label: " + w.label);
            assert.ok(!/Payload|Literal|Delta|Class name|Hold \(ms\)|Counter id|Translate|override|Properties/.test(w.label), w.label);
            if (arg.type === "select") {
                for (const opt of arg.options) { assert.ok(w.options && w.options[opt], act.action + "." + arg.key + "=" + opt); }
            }
        }
    }
    for (const ev of REG.events) {
        const h = R.eventHint(ev.event, ctx());
        assert.ok(!/``|queue_holders|socket|payload|requestId/.test(h), ev.event + ": " + h);
        assert.ok(R.eventGroupOrder().indexOf(R.eventGroup(ev.event, ctx())) >= 0, ev.event);
    }
    assert.equal(R.isPlumbingField("queue_seq") && R.isPlumbingField("gif_dir") && !R.isPlumbingField("username"), true);
    // Counter settings only show what matters for the chosen amount.
    const ca = REG.actions.find((a) => a.action === "counter_adjust").args;
    const vis = (args) => ca.filter((a) => R.argWords("counter_adjust", a, args).visible).map((a) => a.key);
    assert.deepEqual(vis({}), ["counter_id", "operation", "delta_kind", "delta_value"]);
    assert.deepEqual(vis({ delta_kind: "random_int" }), ["counter_id", "operation", "delta_kind", "delta_min", "delta_max"]);
    assert.deepEqual(vis({ operation: "reset" }), ["counter_id", "operation"]);
    // "Another counter" and "Session statistic" ask which one next (rpolish 1).
    const live = { delta_kind: "data_source" };
    assert.deepEqual(vis(Object.assign({ delta_source: "alert.amt_cheered" }, live)),
        ["counter_id", "operation", "delta_kind", "delta_value", "delta_source"]);
    assert.deepEqual(vis(Object.assign({ delta_source: "counter" }, live)),
        ["counter_id", "operation", "delta_kind", "delta_value", "delta_source", "delta_source_id"]);
    const detail = ca.find((a) => a.key === "delta_source_id");
    assert.equal(R.argWords("counter_adjust", detail, Object.assign({ delta_source: "counter" }, live)).label, "Counter to read");
    assert.equal(R.argWords("counter_adjust", detail, Object.assign({ delta_source: "stats" }, live)).label, "Statistic");
    assert.equal(vis(Object.assign({ delta_source: "stats", operation: "reset" }, live)).indexOf("delta_source_id"), -1);
});

test("closed rules name the counter or statistic a live value reads, and filter values as the pickers do", () => {
    const L = (args, extra) => R.actionLabel("counter_adjust", Object.assign({ counter_id: "s", delta_kind: "data_source" }, args),
        ctx(Object.assign({ sourceLabels: { stats: "Session statistic", counter: "Another counter in this template" },
            statLabels: { total_bits: "Total bits" } }, extra)));
    assert.equal(L({ delta_source: "stats", delta_source_id: "total_bits", operation: "set" }), "Set counter “s” to the session statistic “Total bits”");
    assert.equal(L({ delta_source: "counter", delta_source_id: "bits" }), "Add the value of counter “bits” to counter “s”");
    assert.equal(L({ delta_source: "stats" }), "Add the live value of “Session statistic” (none chosen yet) to counter “s”");
    // Filter values use the picker's names when the editor gives them; raw values otherwise.
    const names = { "tier:3000": "Tier 3", "alert_type:bits": "Bits" };
    const fctx = ctx({ filterValueLabel: (ev, key, v) => names[key + ":" + v] || null });
    assert.equal(R.filterSummary({ event: "instant_alert", filter: { alert_type: "sub", tier: "3000" } }, fctx),
        "only if Sub tier is Tier 3");
    assert.equal(R.filterSummary({ event: "next_alert", filter: { username: "bob" } }, fctx), "only if Username is bob");
});

test("template outputs name their template in the event picker (BH12)", () => {
    const c = { registry: { events: [{ event: "counter_changed", label: "x", origin: "template", templates: ["bitcounter"] }] } };
    assert.equal(R.eventLabel("counter_changed", c), "A counter changes (bitcounter)");
    assert.equal(R.eventGroup("counter_changed", c), "Your other templates");
    assert.equal(R.eventGroup("new-message", ctx()), "Chat");
});

test("actions fit the block type; presets per block type (BH8, BH12)", () => {
    assert.equal(R.actionFitsType("set_text", "text"), true);
    assert.equal(R.actionFitsType("set_text", "container"), false);
    assert.equal(R.actionFitsType("wheel_spin", "text"), false);
    assert.equal(R.actionFitsType("timer_start", "image"), false);
    assert.equal(R.actionFitsType("show", "container"), true);
    assert.equal(R.actionFitsType("counter_adjust", "image"), true);
    const ids = (type, extra) => plain(R.presets(Object.assign({ elementType: type }, extra)).map((p) => p.id));
    assert.deepEqual(ids("timer").slice(0, 2), ["timer_follow", "timer_raid"]);
    assert.deepEqual(ids("wheel").slice(0, 2), ["wheel_cheer", "wheel_points"]);
    assert.deepEqual(ids("list").slice(0, 2), ["list_follow", "list_sub"]);
    assert.deepEqual(ids("counter", { counterId: "subs" }).slice(0, 2), ["count_follow", "count_sub"]);
    assert.deepEqual(plain(R.presets({ elementType: "counter", counterId: "subs", alertEvent: "next_alert" })[0].build()),
        { event: "next_alert", filter: { alert_type: "follow" }, action: "counter_adjust",
            args: { counter_id: "subs", operation: "increment", delta_kind: "fixed", delta_value: 1 }, chain: [] });
    assert.ok(ids("marquee").includes("name_text"));
    assert.equal(R.presets({ elementType: "audio" })[2].label, "Play on cheer");
});

test("Confetti: a rule bursts it; its starters burst instead of showing (VI1)", () => {
    assert.equal(R.actionFitsType("confetti_burst", "confetti"), true);
    assert.equal(R.actionFitsType("confetti_burst", "text"), false);
    assert.equal(R.actionName("confetti_burst", ctx()), "Burst confetti");
    assert.equal(R.describeAction("confetti_burst", {}, ctx()).text, "Burst confetti");
    assert.match(R.actionHint("confetti_burst", ctx()), /burst of confetti/);
    assert.equal(R.actionIcon("confetti_burst"), "sparkles");
    const list = R.presets({ elementType: "confetti", alertEvent: "instant_alert" });
    assert.deepEqual(plain(list.map((p) => p.id)), ["confetti_follow", "confetti_sub", "confetti_raid", "confetti_cheer"]);
    assert.ok(list.every((p) => p.build().action === "confetti_burst"), "no Show presets that do nothing visible");
    assert.deepEqual(plain(list[2].build()), { event: "instant_alert", filter: { alert_type: "raid" }, action: "confetti_burst", args: {}, chain: [] });
    assert.equal(R.sentence(list[0].build(), ctx()), "When someone follows → Do burst confetti");
});

test("every action setting has a plain tooltip: no element attributes, ids or old tab names (VI4, BH7)", () => {
    for (const act of REG.actions) {
        for (const arg of act.args || []) {
            const w = R.argWords(act.action, arg, defaultArgs(act));
            assert.ok(w.tip && w.tip.trim(), "tooltip for " + act.action + "." + arg.key);
            assert.doesNotMatch(w.tip, /data-spore|Properties|payload|literal|\(setting|x_max|class/i, act.action + "." + arg.key + ": " + w.tip);
        }
    }
});

