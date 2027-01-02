// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Rules on the feed model (old Behavior-tab rules merged into feeds): the feed core's new
// amounts, per-action text and Twitch request ids, and the runtime's action chain, alert hook
// (queue dequeue / instant replay), Stream Deck and Twitch API sources and the new targets.
// Whole compiled overlays are compared with the old rules in tests/test_spore_rules_parity.py.

import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import path from "node:path";
import { ROOT } from "./helpers/env.mjs";
import { setupRuntime } from "./helpers/spore_runtime.mjs";

const require = createRequire(import.meta.url);
const C = require(path.join(ROOT, "assets/default_assets/spore_studio/spore_feed_core.js"));

function withRandom(value, fn) {
    const real = Math.random;
    Math.random = () => value;
    try { return fn(); } finally { Math.random = real; }
}

test("actionAmount: fixed, random whole and decimal numbers, live values and units", () => {
    const item = { value: 7 };
    assert.equal(C.actionAmount({ amount: "result" }, item), 7);
    assert.equal(C.actionAmount({ amount: "fixed", fixed: "3", unit: "min" }, item), 180);
    withRandom(0.99, () => {
        assert.equal(C.actionAmount({ amount: "random_int", min: 2, max: 4 }, item), 4);
        assert.equal(C.actionAmount({ amount: "random_int", min: 4, max: 2 }, item), 4);
        assert.equal(C.actionAmount({ amount: "random_float", min: 1, max: 2, decimals: 1 }, item), 2);
    });
    withRandom(0, () => assert.equal(C.actionAmount({ amount: "random_int", min: 2, max: "" }, item), 2));
    assert.equal(C.actionAmount({ amount: "source", fallback: 4 }, item), 4);
    assert.equal(C.actionAmount({ amount: "source", fallback: "" }, item), 1);
    assert.equal(C.actionAmount({ amount: "source", fallback: 4 }, item, { source: () => "12" }), 12);
    assert.equal(C.actionAmount({ amount: "source", fallback: 4 }, item, { source: () => "n/a" }), 4);
});

test("actionText: the event's own fields win, {value} is the shown value, blank means the Value step", () => {
    const item = C.buildItem({ value: { number: "{amount} * 2", round: 2, text: "" } }, { username: "Ann", amount: 1.5, user: { name: "A" } });
    assert.equal(item.shown, "3.00");
    assert.ok(!Object.keys(item).includes("shown"));
    assert.equal(C.actionText({ text: "{username} {value} {user.name}{nothing}" }, item, { username: "Raw", user: { name: "N" } }), "Raw 3.00 N");
    assert.equal(C.actionText({ text: "" }, item, {}), null);
    assert.equal(C.actionText({}, item, {}), null);
    assert.equal(C.twitchRequestId("my-el", "rule2"), "spore_tw_my_el_rule2");
    assert.equal(C.twitchRequestId(null, ""), "spore_tw_el_el");
});

function rig(html, feeds, opts = {}) {
    const s = setupRuntime(Object.assign({ html }, opts));
    s.win.__sporeAlertSystem = opts.system || "queue";
    if (opts.hook !== false) { s.win.__sporeFeedAlertHook = true; }
    s.win.__sporeFeeds = feeds.map((f, i) => Object.assign({ id: "f" + i, v: 2, enabled: true, filters: {}, value: {}, timing: {} }, f));
    s.I.sporeInitFeeds();
    s.$ = (id) => s.doc.getElementById(id);
    return s;
}

test("actions chain: delay_ms waits after the previous action starts; without it they run together", () => {
    const s = rig('<div id="t">x</div>', [{ elementId: "t", source: { kind: "event", events: ["go"] }, actions: [
        { target: "set_text", text: "one" },
        { target: "set_text", text: "two", delay_ms: 300 },
        { target: "set_text", text: "three", delay_ms: 0 },
        { target: "set_text", text: "four", delay_ms: 200 },
    ] }]);
    s.socket._recv("go", {});
    assert.equal(s.$("t").textContent, "one");
    s.clock.tick(299);
    assert.equal(s.$("t").textContent, "one");
    s.clock.tick(1);
    // "three" (delay_ms 0) runs right after "two", in a later tick, like a rule's chain.
    assert.deepEqual(s.win.__setText.map((r) => r[1]), ["one", "two", "three"]);
    s.clock.tick(199);
    assert.equal(s.$("t").textContent, "three");
    s.clock.tick(1);
    assert.equal(s.$("t").textContent, "four");
});

test("the alert hook runs alert rules where the boilerplate calls it, and replays skip counting", () => {
    const html = '<div id="t">x</div><div class="spore-list" id="l"><div class="spore-list-rows"></div></div>';
    const feeds = [
        { elementId: "t", source: { kind: "event", events: ["next_alert", "instant_alert"] }, actions: [{ target: "set_text", text: "{username}" }] },
        { elementId: "l", source: { kind: "event", events: ["next_alert"] }, actions: [{ target: "list_add", text: "{username}" }] },
        { elementId: "t", source: { kind: "event", events: ["chat"] }, actions: [{ target: "show" }] },
    ];
    const s = rig(html, feeds);
    s.socket._recv("next_alert", { username: "Arrived" });
    assert.equal(s.$("t").textContent, "x", "queued alerts wait for the dequeue");
    s.I.sporeFeedAlert("instant_alert", { username: "Wrong" });
    assert.equal(s.$("t").textContent, "x", "only this overlay's alert event");
    s.I.sporeFeedAlert("next_alert", { username: "Ann" });
    assert.equal(s.$("t").textContent, "Ann");
    const rows = () => s.$("l").querySelectorAll(".spore-list-row").length;
    const before = rows();
    s.I.sporeFeedAlert("next_alert", { username: "Re", is_replay: true });
    assert.equal(s.$("t").textContent, "Re");
    assert.equal(rows(), before, "a replay never adds a row twice");
    // Without the hook (an overlay compiled before the merge) feeds listen on the socket.
    const old = rig('<div id="t">x</div>', [feeds[0]], { hook: false });
    old.socket._recv("next_alert", { username: "Now" });
    assert.equal(old.$("t").textContent, "Now");
    old.I.sporeFeedAlert("next_alert", { username: "Never" });
    assert.equal(old.$("t").textContent, "Now");
});

test("Stream Deck rules listen to the key's event; Twitch API rules to their own response", () => {
    const s = rig('<div id="a">a</div><div id="b">b</div>', [
        { elementId: "a", source: { kind: "streamdeck", streamdeck_action: "go", events: ["tpl_go"] }, actions: [{ target: "set_text", text: "pressed {n}" }] },
        { elementId: "b", source: { kind: "twitch_api", requestId: "spore_tw_b_f1" },
          filters: { rules: [{ field: "success", op: "eq", value: "true" }] }, actions: [{ target: "set_text", text: "{data.0.login}" }] },
    ]);
    s.socket._recv("tpl_go", { n: 2 });
    assert.equal(s.$("a").textContent, "pressed 2");
    s.socket._recv("twitch-api-response", { requestId: "spore_tw_other", success: true, data: [{ login: "x" }] });
    s.socket._recv("twitch-api-response", { requestId: "spore_tw_b_f1", success: false, data: [{ login: "y" }] });
    assert.equal(s.$("b").textContent, "b");
    s.socket._recv("twitch-api-response", { requestId: "spore_tw_b_f1", success: true, data: [{ login: "z" }] });
    assert.equal(s.$("b").textContent, "z");
});

test("template outputs match on dotted fields", () => {
    const s = rig('<div id="a">a</div>', [{ elementId: "a", source: { kind: "template_output",
        template_output: { template: "wheel", event: "won", match: { "prize.kind": "big" } } }, actions: [{ target: "set_text", text: "{prize.name}" }] }]);
    s.socket._recv("template_output", { template: "wheel", event: "won", data: { prize: { kind: "small", name: "no" } } });
    assert.equal(s.$("a").textContent, "a");
    s.socket._recv("template_output", { template: "wheel", event: "won", data: { prize: { kind: "big", name: "Car" } } });
    assert.equal(s.$("a").textContent, "Car");
});

test("set_text: never on containers; an action's own text skips the data display", () => {
    const s = rig('<div id="box" data-spore-type="container"><div id="in">in</div></div><div id="d">-</div>', [
        { elementId: "box", elementType: "container", source: { kind: "event", events: ["go"] }, actions: [{ target: "set_text", text: "wipe" }] },
        { elementId: "d", source: { kind: "event", events: ["go"] }, actions: [{ target: "set_text", text: "own" }] },
    ]);
    s.win.__sporeDataDisplays = [{ elementId: "d", feed: true }];
    s.socket._recv("go", {});
    assert.equal(s.$("in").textContent, "in");
    assert.equal(s.$("d").textContent, "own");
});

test("show_for passes its own entrance/exit (\"none\" too) and restarts its timer", () => {
    const calls = [];
    const s = rig('<div id="a" data-spore-hidden="true">a</div>', [{ elementId: "a", source: { kind: "event", events: ["go"] },
        actions: [{ target: "show_for", options: { seconds: 1, anim_in: "none", anim_out: "motion" } }] }], {
        before(win) {
            win.sporeShow = (id, ov) => { calls.push(["show", id, ov]); win.document.getElementById(id).removeAttribute("data-spore-hidden"); };
            win.sporeHide = (id, ov) => { calls.push(["hide", id, ov]); win.document.getElementById(id).setAttribute("data-spore-hidden", "true"); };
        },
    });
    s.socket._recv("go", {});
    s.clock.tick(600);
    s.socket._recv("go", {});
    s.clock.tick(600);
    assert.equal(s.$("a").hasAttribute("data-spore-hidden"), false);
    s.clock.tick(400);
    assert.deepEqual(JSON.parse(JSON.stringify(calls)), [["show", "a", { animIn: "none" }], ["show", "a", { animIn: "none" }], ["hide", "a", { animIn: "none" }]]);
});

test("motion targets: random spot, transform and wiggle", () => {
    const s = rig('<div id="sporeRoot"><div id="a">a</div></div>', [{ elementId: "a", source: { kind: "event", events: ["go"] }, actions: [
        { target: "randomize_position", options: { x_min: 5, x_max: 5, y_min: 7, y_max: "" } },
        { target: "set_transform", options: { translate_x: 10, translate_y: "", rotate_deg: "15", scale: "x" } },
    ] }, { elementId: "a", source: { kind: "event", events: ["wig"] }, actions: [
        { target: "transform_jitter", options: { rotate_range: 10, translate_range: 0, scale_min: 1, scale_max: 1, duration_ms: 0 } },
    ] }, { elementId: "a", source: { kind: "event", events: ["wig0"] }, actions: [
        { target: "transform_jitter", options: { duration_ms: 0 } },
    ] }, { elementId: "a", source: { kind: "event", events: ["still"] }, actions: [
        { target: "transform_jitter", options: { rotate_range: 0, translate_range: 0 } },
    ] }], { random: 1 });
    s.socket._recv("go", {});
    assert.equal(s.$("a").style.left, "6px");
    assert.equal(s.$("a").style.transform, "translateX(10px) rotate(15deg)");
    // "Wiggles for" 0 s (what migrated old rules get): one random jump that stays, as before.
    s.socket._recv("wig", {});
    assert.equal(s.$("a").style.transform, "rotate(10.00deg) scale(1.0000)");
    // Ranges not set: the catalog defaults move it (up to 10 px and 8 degrees).
    s.socket._recv("wig0", {});
    assert.equal(s.$("a").style.transform, "translate(10.00px, 10.00px) rotate(8.00deg)");
    // Both set to 0 (a migrated old rule): nothing moves.
    s.socket._recv("still", {});
    assert.equal(s.$("a").style.transform, "translate(10.00px, 10.00px) rotate(8.00deg)");
});

test("V-usability-9: Wiggle at random jiggles back and forth for a moment and settles on the block's own transform", () => {
    const feeds = [{ elementId: "a", source: { kind: "event", events: ["wig"] }, actions: [
        { target: "transform_jitter", options: { rotate_range: 10, translate_range: 0 } },
    ] }, { elementId: "a", source: { kind: "event", events: ["wig2"] }, actions: [
        { target: "transform_jitter", options: { rotate_range: 8, translate_range: 10, scale_min: 1, scale_max: 1.2, duration_ms: 1000 } },
    ] }];
    // In OBS (Web Animations): poses over the block's own transform, starting and ending on it.
    const s = rig('<div id="a" style="transform: rotate(3deg)">a</div>', feeds, { random: 1 });
    const runs = [];
    s.$("a").animate = (frames, opts) => {
        const anim = { cancelled: false, cancel() { this.cancelled = true; }, onfinish: null };
        runs.push({ frames: frames.map((f) => f.transform), opts, anim });
        return anim;
    };
    s.socket._recv("wig", {});
    assert.equal(runs.length, 1);
    const [first] = runs;
    assert.equal(first.opts.duration, 600, "0.6 s when not set");
    assert.equal(first.frames[0], "rotate(3deg)");
    assert.equal(first.frames[first.frames.length - 1], "rotate(3deg)", "settles back on its own transform");
    const turns = first.frames.slice(1, -1).map((t) => Number(/^rotate\(3deg\) rotate\((-?[\d.]+)deg\)$/.exec(t)[1]));
    assert.ok(turns.length >= 3, "several poses: " + first.frames.join(" | "));
    assert.ok(turns.every((d, i) => i === 0 || Math.sign(d) === -Math.sign(turns[i - 1])), "turns back and forth: " + turns);
    assert.ok(Math.abs(turns[turns.length - 1]) < Math.abs(turns[0]), "and calms down: " + turns);
    assert.ok(turns.every((d) => Math.abs(d) <= 10));
    assert.equal(s.$("a").style.transform, "rotate(3deg)", "nothing is left on the block");
    // Another wiggle while one plays replaces it.
    s.socket._recv("wig2", {});
    assert.equal(first.anim.cancelled, true);
    assert.equal(runs[1].opts.duration, 1000);
    assert.match(runs[1].frames[1], /^rotate\(3deg\) translate\(-?[\d.]+px, -?[\d.]+px\) rotate\(-?[\d.]+deg\) scale\([\d.]+\)$/);

    // Without Web Animations: inline poses on a timer, then the inline transform comes back.
    const t = rig('<div id="a" style="transform: rotate(3deg)">a</div>', feeds, { random: 1 });
    t.$("a").animate = undefined;
    t.socket._recv("wig", {});
    assert.match(t.$("a").style.transform, /^rotate\(3deg\) rotate\(10\.00deg\)$|^rotate\(3deg\) rotate\([\d.]+deg\)$/);
    const seen = new Set([t.$("a").style.transform]);
    for (let i = 0; i < 6; i++) { t.clock.tick(100); seen.add(t.$("a").style.transform); }
    assert.ok(seen.size >= 3, "it moves several times: " + [...seen].join(" | "));
    t.clock.tick(1000);
    assert.equal(t.$("a").style.transform, "rotate(3deg)", "back where it was");
});

test("counter_adjust builds the old delta spec and re-reads session stats first", () => {
    const seen = [];
    const s = rig('<div id="a">a</div>', [{ elementId: "a", source: { kind: "event", events: ["go"] }, actions: [
        { target: "counter_adjust", options: { counter_id: "subs", operation: "set" }, amount: "fixed", fixed: 4 },
        { target: "counter_adjust", options: { counter_id: "subs" }, amount: "random_float", min: 1, max: 2, decimals: 1 },
        { target: "counter_adjust", options: { counter_id: "subs" }, amount: "source", source: "stats", source_id: "total", fallback: 2 },
        { target: "counter_adjust", options: { counter_id: "subs" } },
    ] }]);
    s.I.__eval("sporeCounterAdjust = function (c, op, spec, p) { window.__adj.push([c, op, spec, p.n]); }; " +
        "sporeDbGet = function (path, cb) { window.__adj.push(['db', path]); cb({ total: 9 }); };");
    s.win.__adj = seen;
    s.socket._recv("go", { n: 5, amount: 3 });
    assert.deepEqual(JSON.parse(JSON.stringify(seen)), [
        ["subs", "set", { kind: "fixed", value: 4 }, 5],
        ["subs", "increment", { kind: "random_float", min: 1, max: 2, decimals: 1 }, 5],
        ["db", "statistics/session"],
        ["subs", "increment", { kind: "data_source", source: "stats", source_id: "total", fallback: 2 }, 5],
        ["subs", "increment", { kind: "fixed", value: 3 }, 5],
    ]);
    assert.equal(s.win.__sporeStatsCache.total, 9);
});

test("counter_adjust's live value carries which value: Database path and key, Twitch rule and path, alert type (C1)", () => {
    const seen = [];
    const s = rig('<div id="a">a</div>', [{ elementId: "a", source: { kind: "event", events: ["go"] }, actions: [
        { target: "counter_adjust", options: { counter_id: "c" }, amount: "source", source: "runtime", runtime_path: "scores", runtime_key: "top", fallback: 0 },
        { target: "counter_adjust", options: { counter_id: "c" }, amount: "source", source: "twitch", twitch_binding: "req1", twitch_path: "data.0.n", fallback: 1 },
        { target: "counter_adjust", options: { counter_id: "c" }, amount: "source", source: "alert.amount", alert_type_filter: "bit", tier_filter: "any", fallback: 0 },
    ] }]);
    s.I.__eval("sporeCounterAdjust = function (c, op, spec, p) { window.__adj.push([spec, spec.source === 'alert.amount' ? sporeRandomDelta(spec) : null]); }; " +
        "sporeLoadDoc = function (path, cb) { cb(); };");
    s.win.__adj = seen;
    s.socket._recv("go", { alert_type: "follow", amount: 3 });
    s.socket._recv("go", { alert_type: "bit", amount: 3 });
    const got = JSON.parse(JSON.stringify(seen));
    assert.deepEqual(got[0][0], { kind: "data_source", source: "runtime", fallback: 0, runtime_path: "scores", runtime_key: "top" });
    assert.deepEqual(got[1][0], { kind: "data_source", source: "twitch", fallback: 1, twitch_binding: "req1", twitch_path: "data.0.n" });
    assert.deepEqual(got[2][0], { kind: "data_source", source: "alert.amount", fallback: 0, alert_type_filter: "bit", tier_filter: "any" });
    assert.equal(got[2][1], 0, "a follow isn't a cheer: the fallback");
    assert.equal(got[5][1], 3, "a cheer's amount");
});

test("list_add with the list's row template; play_media passes the fade-in", () => {
    const played = [];
    const s = rig('<div id="l" class="spore-list" data-spore-list-template="{username}!"><div class="spore-list-rows"></div></div><div id="m">m</div>', [
        { elementId: "l", source: { kind: "event", events: ["go"] }, actions: [{ target: "list_add", options: { row_from: "list", fallback: "anon" } }] },
        { elementId: "m", source: { kind: "event", events: ["go"] }, actions: [{ target: "play_media", options: { volume: 0.5, fade_in_ms: 250 } }] },
    ], { before(win) { win.sporePlayMediaAudio = (id, over) => played.push([id, over]); } });
    s.socket._recv("go", {});
    assert.deepEqual(s.$("l").querySelectorAll(".spore-list-row").map((r) => r.textContent), ["anon!"]);
    assert.deepEqual(JSON.parse(JSON.stringify(played)), [["m", { volume: 0.5, fade_in_ms: 250 }]]);
});

test("alert kind and tier checks only apply to alerts; other events of the rule pass them", () => {
    const f = { alert_types: ["raid"], tier: "any" };
    // No event name (the editor's test panel): a payload without an alert kind isn't an alert.
    assert.equal(C.filterPasses(f, { winners: ["u2"] }, null), true);
    assert.equal(C.filterPasses(f, { alert_type: "follow" }, null), false);
    assert.equal(C.filterPasses({ tier: "2" }, { tier: 1000 }, null), false);
    // With the event name, only next_alert / instant_alert are alerts.
    assert.equal(C.filterPasses(f, { type: "follower" }, null, "twitch_goal_progress"), true);
    assert.equal(C.filterPasses(f, { alert_type: "follow" }, null, "next_alert"), false);
    assert.equal(C.filterPasses(f, { alert_type: "raid" }, null, "instant_alert"), true);
    assert.equal(C.filterPasses({ alert_types: ["raid"], rules: [{ field: "n", op: "gt", value: 1 }] }, { n: 0 }, null, "giveaway_winner"), false,
        "the rule's own checks still apply");
    assert.equal(C.filterReport(f, { winners: ["u2"] }).length, 0, "no alert-type line for a non-alert");
    assert.equal(C.filterReport(f, { alert_type: "sub" }, "next_alert")[0].ok, false);
    assert.equal(C.isAlertPayload({}, "instant_alert"), true);
    assert.equal(C.isAlertPayload({ alert_type: "raid" }, "giveaway_winner"), false);

    const s = rig('<div id="a">a</div>', [{ elementId: "a", source: { kind: "event", events: ["instant_alert", "next_alert", "giveaway_winner"] },
        filters: { alert_types: ["raid"] }, actions: [{ target: "set_text", text: "{username}" }] }]);
    s.socket._recv("giveaway_winner", { winners: ["u2"], username: "u2" });
    assert.equal(s.$("a").textContent, "u2", "a giveaway winner runs the rule");
    s.win.sporeFeedAlert("next_alert", { alert_type: "follow", username: "f1" });
    assert.equal(s.$("a").textContent, "u2", "a follow doesn't");
    s.win.sporeFeedAlert("next_alert", { alert_type: "raid", username: "r1" });
    assert.equal(s.$("a").textContent, "r1", "a raid does");
});

test("{alert_type} and {tier} read the same in the Value step and an action's own text", () => {
    const feed = { value: { number: "if({alert_type} = \"bit\", {tier}, 0)", text: "{alert_type} t{tier}" } };
    const payload = { alert_type: "cheer", tier: "1000", username: "dan" };
    const item = C.buildItem(feed, payload);
    assert.equal(item.text, "cheer t1000");
    assert.equal(C.actionText({ text: "{alert_type} t{tier}" }, item, payload), "cheer t1000");
    assert.equal(item.value, 1, "formulas still see the alert kind and tier level");
    assert.equal(item.alert_type, "bit");
    // A payload that only says "type" still reads the kind in text.
    assert.equal(C.buildItem({ value: { text: "{alert_type}" } }, { type: "cheer" }).text, "bit");
});

test("durations: m:ss under an hour, h:mm:ss from an hour", () => {
    assert.equal(C.mod(59, "duration"), "0:59");
    assert.equal(C.mod(600, "duration"), "10:00");
    assert.equal(C.mod(3599, "duration"), "59:59");
    assert.equal(C.mod(3600, "duration"), "1:00:00");
    assert.equal(C.mod(3725, "duration"), "1:02:05");
    assert.equal(C.mod(10800, "duration"), "3:00:00");
    assert.equal(C.render("Add {amount|duration} to the timer", { amount: 10800 }), "Add 3:00:00 to the timer");
});

test("a live value filtered to one alert kind keeps its last value on other alerts", () => {
    const s = rig('<span id="t">-</span>', [{ elementId: "t", source: { kind: "value", events: [],
        value: { kind: "data_source", source: "alert.username", alert_type_filter: "follow", fallback: 0 },
        refresh_on: ["next_alert"], refresh_ms: 0 }, actions: [{ target: "set_text" }] }], { hook: false });
    assert.equal(s.$("t").textContent, "-", "the block's own text until the first follow");
    s.socket._recv("next_alert", { alert_type: "raid", username: "zed" });
    assert.equal(s.$("t").textContent, "-");
    s.socket._recv("next_alert", { alert_type: "follow", username: "alice" });
    assert.equal(s.$("t").textContent, "alice");
    s.socket._recv("next_alert", { alert_type: "bit", username: "bob" });
    assert.equal(s.$("t").textContent, "alice", "a cheer doesn't reset it to 0");
    s.socket._recv("next_alert", { alert_type: "follow", username: "carl" });
    assert.equal(s.$("t").textContent, "carl");
});

test("a live value read from another counter follows that counter", () => {
    const s = setupRuntime({ html: '<span id="cnt">0</span><span id="t">x</span>' });
    s.win.__sporeCounterMeta.c = { elementId: "cnt", initial_value: 0 };
    s.win.__sporeCounters.c = 0;
    s.win.__sporeFeeds = [
        { id: "f0", v: 2, enabled: true, elementId: "t", filters: {}, timing: {}, value: { text: "count is {value}" },
          source: { kind: "value", events: [], value: { kind: "data_source", source: "counter", source_id: "c" }, refresh_on: [], refresh_ms: 0 },
          actions: [{ target: "set_text" }] },
        // Reads the counter and adds to it: must not loop.
        { id: "f1", v: 2, enabled: true, elementId: "cnt", filters: {}, timing: {}, value: {},
          source: { kind: "value", events: [], value: { kind: "data_source", source: "counter", source_id: "c" }, refresh_on: [], refresh_ms: 0 },
          actions: [{ target: "counter_adjust", options: { counter_id: "c" }, amount: "fixed", fixed: 1 }] },
    ];
    s.I.sporeInitFeeds();
    const start = s.win.__sporeCounters.c;
    s.I.sporeCounterAdjust("c", "increment", { kind: "fixed", value: 10 }, {});
    assert.equal(s.win.__sporeCounters.c, start + 11, "the counter's own rule ran once, without looping");
    assert.equal(s.doc.getElementById("t").textContent, "count is " + (start + 11));
});

/* ------------------------------------------------------------------ live values: which event they read */

const value = (elementId, source, extra = {}, target = "set_text") => ({ elementId, source: Object.assign({ kind: "value", value: source, refresh_ms: 0, refresh_on: [] }, extra), actions: [{ target }] });
const BOTH = ["instant_alert", "next_alert"];

test("a live value read from an alert keeps the alert on screen while chat and the next alert arrive", () => {
    const s = rig('<span id="a"></span><span id="w"></span><span id="c"></span>', [
        value("a", { source: "alert.username" }, { refresh_ms: 1000, refresh_on: BOTH }),
        { elementId: "w", source: { kind: "event", events: ["new-message"] }, actions: [{ target: "set_text" }] },
        value("c", { source: "chat.username" }, { refresh_ms: 1000 }),
    ]);
    const play = (name) => s.win.sporeFeedAlert("next_alert", { alert_type: "follow", username: name });
    for (const name of ["A", "B", "C"]) { s.socket._recv("instant_alert", { type: "follow", username: name }); s.socket._recv("next_alert", { alert_type: "follow", username: name }); }
    s.clock.tick(1000);
    assert.equal(s.$("a").textContent, "", "nothing has played yet");
    play("A");
    assert.equal(s.$("a").textContent, "A");
    s.socket._recv("new-message", { username: "Chatty", message: "hi" });
    s.clock.tick(17000);
    assert.equal(s.$("a").textContent, "A", "not the last chatter");
    assert.equal(s.$("c").textContent, "Chatty");
    play("B");
    assert.equal(s.$("a").textContent, "B");
    s.clock.tick(1000);
    assert.equal(s.$("c").textContent, "Chatty", "not the last alert");
});

test("a live value that only listens to the other alert event reads that one", () => {
    const s = rig('<span id="a"></span><span id="b"></span>', [
        value("a", { source: "alert.username" }, { refresh_ms: 1000, refresh_on: ["instant_alert"] }),
        value("b", { source: "alert.username" }, { refresh_ms: 1000 }),
    ]);
    s.win.sporeFeedAlert("next_alert", { alert_type: "follow", username: "Playing" });
    s.socket._recv("instant_alert", { type: "follow", username: "Arrived" });
    s.clock.tick(2000);
    assert.deepEqual([s.$("a").textContent, s.$("b").textContent], ["Arrived", "Playing"]);
});

test("alerts paused stays paused whatever else happens", () => {
    const s = rig('<span id="p"></span><span id="w"></span>', [
        value("p", { source: "alerts.paused" }, { refresh_ms: 1000 }),
        { elementId: "w", source: { kind: "event", events: ["new-message"] }, actions: [{ target: "set_text" }] },
    ]);
    s.socket._recv("alerts_paused", { paused: true });
    s.socket._recv("new-message", { username: "Chatty" });
    s.clock.tick(3000);
    assert.equal(s.$("p").textContent, "true");
});

test("an action's live value is the alert the rule runs on, also after a wait", () => {
    const s = rig('<span id="n"></span>', [{ elementId: "n", source: { kind: "event", events: BOTH }, actions: [
        { target: "counter_adjust", options: { counter_id: "n" }, amount: "source", source: "alert.amt_cheered", fallback: 0, delay_ms: 500 }] }]);
    s.win.__sporeCounterMeta.n = { elementId: "n", initial_value: 0 };
    s.win.sporeFeedAlert("next_alert", { alert_type: "bit", amt_cheered: 100 });
    s.win.sporeFeedAlert("next_alert", { alert_type: "bit", amt_cheered: 5 });
    s.socket._recv("new-message", { username: "x" });
    s.clock.tick(500);
    assert.equal(s.win.__sporeCounters.n, 105);
});

test("data displays show the alert on screen too, and one counting action doesn't see a replay", () => {
    const s = rig('<span id="d"></span><span id="n"></span>', [value("n", { source: "alert.amt_cheered" }, { refresh_on: BOTH }, "counter_increment")]);
    s.win.__sporeCounterMeta.n = { elementId: "n", initial_value: 0 };
    s.win.__sporeDataDisplays.push({ elementId: "d", source: { source: "alert.username" }, refresh_on: BOTH });
    s.win.sporeDataDisplayEvent("next_alert", { alert_type: "bit", username: "Waiting" });
    assert.equal(s.$("d").textContent, "");
    s.win.sporeFeedAlert("next_alert", { alert_type: "bit", username: "Ann", amt_cheered: 100 });
    s.win.sporeDataDisplayEvent("new-message", { username: "Chatty" });
    assert.equal(s.$("d").textContent, "Ann");
    s.win.sporeFeedAlert("next_alert", { alert_type: "bit", username: "Old", amt_cheered: 70, is_replay: true });
    assert.equal(s.$("d").textContent, "Old");
    s.clock.tick(5000);
    assert.equal(s.win.__sporeCounters.n, 100);
});

/* ------------------------------------------------------------------ live values: adding */

test("a live value that adds counts every alert once: not at the start, equal amounts too", () => {
    const s = rig('<span id="n"></span>', [value("n", { source: "alert.amt_cheered" }, { refresh_on: BOTH, refresh_ms: 1000 }, "counter_increment")]);
    s.win.__sporeCounterMeta.n = { elementId: "n", initial_value: 0 };
    assert.equal(s.win.__sporeCounters.n, undefined, "nothing added by loading");
    const cheer = (n) => s.win.sporeFeedAlert("next_alert", { alert_type: "bit", amt_cheered: n });
    for (const n of [100, 100, 50]) { s.socket._recv("instant_alert", { type: "cheer", amt_cheered: n }); cheer(n); s.clock.tick(5000); }
    assert.equal(s.win.__sporeCounters.n, 250);
    s.win.sporeFeedAlert("next_alert", { alert_type: "follow", username: "a" });
    assert.equal(s.win.__sporeCounters.n, 250, "an alert without bits adds nothing");
});

test("a live value of another counter adds when it changes, not when the saved count loads", () => {
    const s = rig('<span id="n"></span><span id="src"></span>', [value("n", { source: "counter", source_id: "src" }, {}, "counter_increment")]);
    s.win.__sporeCounterMeta.n = { elementId: "n", initial_value: 0 };
    s.win.__sporeCounterMeta.src = { elementId: "src", initial_value: 40 };
    s.I.sporeCounterHydrate("src");
    assert.equal(s.win.__sporeCounters.n, undefined);
    s.I.sporeCounterAdjust("src", "increment", { kind: "fixed", value: 2 }, {});
    assert.equal(s.win.__sporeCounters.n, 42);
});

test("a live value with nothing to set doesn't set the counter at the start", () => {
    const s = rig('<span id="n"></span>', [value("n", { source: "alert.amt_cheered" }, { refresh_on: BOTH }, "counter_set")]);
    s.win.__sporeCounterMeta.n = { elementId: "n", initial_value: 0 };
    assert.equal(s.win.__sporeCounters.n, undefined);
    s.win.sporeFeedAlert("next_alert", { alert_type: "bit", amt_cheered: 30 });
    assert.equal(s.win.__sporeCounters.n, 30);
});

/* ------------------------------------------------------------------ the Database and Twitch answers */

const answer = (s, doc) => {
    const asked = s.socket.emitted.filter((e) => e[0] === "get_data");
    s.socket._recv("get_data", { request_id: asked[asked.length - 1][1].request_id, data: doc });
};

test("a value saved in the Database shows, follows changes and works as an amount", () => {
    const s = rig('<span id="v"></span><span id="n"></span>', [
        value("v", { source: "runtime", runtime_path: "foo/bar.x", runtime_key: "best.score", fallback: "none" }, { refresh_ms: 1000 }),
        { elementId: "n", source: { kind: "event", events: ["go"] }, actions: [
            { target: "counter_adjust", options: { counter_id: "n" }, amount: "source", source: "runtime", runtime_path: "foo/bar.x", runtime_key: "best.score", fallback: 3 }] },
    ]);
    s.win.__sporeCounterMeta.n = { elementId: "n", initial_value: 10 };
    assert.equal(s.$("v").textContent, "none");
    answer(s, { best: { score: 5 } });
    assert.equal(s.$("v").textContent, "5");
    s.clock.tick(1000);
    answer(s, { best: { score: 6 } });
    assert.equal(s.$("v").textContent, "6");
    s.socket._recv("go", {});
    assert.equal(s.win.__sporeCounters.n, undefined, "reads today's value first");
    answer(s, { best: { score: 7 } });
    assert.equal(s.win.__sporeCounters.n, 17);
    s.socket._recv("go", {});
    answer(s, {});
    assert.equal(s.win.__sporeCounters.n, 20, "missing: the fallback");
    s.socket._recv("go", {});
    answer(s, { best: { score: "lots" } });
    assert.equal(s.win.__sporeCounters.n, 23, "not a number: the fallback, never NaN");
});

test("part of a Twitch answer: Twitch's own path works, and the value shows when the answer comes", () => {
    const s = rig('<span id="a"></span><span id="b"></span><span id="r"></span>', [
        value("a", { source: "twitch", twitch_binding: "r1", twitch_path: "data.0.login" }),
        value("b", { source: "twitch", twitch_binding: "r1", twitch_path: "data.data.0.login" }),
        { elementId: "r", source: { kind: "twitch_api", requestId: "r1" }, value: { text: "got {success}" }, actions: [{ target: "set_text" }] },
    ]);
    s.socket._recv("twitch-api-response", { success: false, error: "Twitch API not initialized", requestId: "r1" });
    assert.equal(s.$("r").textContent, "", "not an answer yet: it is asked again");
    s.socket._recv("twitch-api-response", { success: true, data: { data: [{ login: "ann" }] }, requestId: "r1" });
    assert.deepEqual([s.$("a").textContent, s.$("b").textContent, s.$("r").textContent], ["ann", "ann", "got true"]);
});

test("transforms follow the alert on screen", () => {
    const s = setupRuntime({ html: '<div id="sporeRoot"></div><div id="e"></div>' });
    s.win.__sporeAlertSystem = "queue";
    s.win.__sporeFeedAlertHook = true;
    const rule = (source) => ({ property: "translate_x", in_min: 0, in_max: 100, out_min: 0, out_max: 100, source });
    s.win.__sporeTransforms = { canvas: [rule({ kind: "value", value: { source: "alert.amt_cheered", fallback: 0 }, refresh_on: BOTH })],
        elements: { e: [rule({ kind: "event", events: BOTH })] } };
    s.I.sporeInitTransforms();
    s.socket._recv("instant_alert", { type: "cheer", alert_type: "cheer", amt_cheered: 90 });
    assert.equal(s.doc.getElementById("e").style.transform || "", "");
    s.win.sporeFeedAlert("next_alert", { alert_type: "bit", amt_cheered: 40, gift_qty: 0 });
    assert.equal(s.doc.getElementById("e").style.transform, "translate(40px, 0px)");
    assert.equal(s.doc.getElementById("sporeRoot").style.transform, "translate(40px, 0px)");
});
