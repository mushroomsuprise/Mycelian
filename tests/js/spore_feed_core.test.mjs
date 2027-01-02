// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Spore Studio data feed core (assets/default_assets/spore_studio/spore_feed_core.js): payload
// helpers, filters and rate limits, text templates and modifiers, the formula tokenizer and
// parser, feed items, action amounts and old-feed upgrades. The script is a UMD-style file, so it
// is required directly (no window). Formula results are also covered case by case in
// feed_formula.test.mjs (shared with the Python mirror) and the runtime in
// spore_rules_runtime.test.mjs.

import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import path from "node:path";
import { ROOT, makeWindow, loadScript } from "./helpers/env.mjs";

const require = createRequire(import.meta.url);
const SRC = "assets/default_assets/spore_studio/spore_feed_core.js";
const C = require(path.join(ROOT, SRC));

function withNow(start, fn) {
    const real = Date.now;
    let now = start;
    Date.now = () => now;
    try { return fn((ms) => { now += ms; }); } finally { Date.now = real; }
}

function withRandom(value, fn) {
    const real = Math.random;
    Math.random = () => value;
    try { return fn(); } finally { Math.random = real; }
}

/* ------------------------------------------------------------------ loading */

test("the same API is on window in a browser and on module.exports in node", () => {
    const win = makeWindow();
    loadScript(win, SRC, { expose: false });
    const api = win.SporeFeedCore;
    assert.ok(api);
    assert.deepEqual(Object.keys(api).sort(), Object.keys(C).sort());
    assert.equal(api.run("{a} * 2", { a: 4 }).value, 8);
    assert.deepEqual(Array.from(C.FUNCTIONS).sort(), ["abs", "ceil", "clamp", "floor", "if", "len", "max", "min", "number", "pick", "random", "randomf", "round"]);
    assert.deepEqual(C.UNITS, { s: 1, min: 60, h: 3600 });
});

/* ------------------------------------------------------------------ what happened */

test("{what_happened} says what an alert is about, in a rule's text and an action's own text", () => {
    const say = (payload) => C.whatHappened(payload);
    assert.equal(say({ type: "follow" }), "followed");
    assert.equal(say({ alert_type: "subscription" }), "subscribed");
    assert.equal(say({ type: "resub", resub_month: 12 }), "resubscribed (12 months)");
    assert.equal(say({ type: "giftsub", gift_qty: 1 }), "gifted 1 sub");
    assert.equal(say({ type: "giftsub", gift_qty: 5 }), "gifted 5 subs");
    assert.equal(say({ type: "cheer", amt_cheered: 1500 }), "cheered 1,500 bits");
    assert.equal(say({ type: "cheer", amount: 100, platform: "kick" }), "cheered 100 Kicks");
    assert.equal(say({ type: "donation", amount: 12.5, currency: "EUR" }), "tipped 12.50 EUR");
    assert.equal(say({ type: "donation", donation_amount: 5 }), "tipped 5");
    assert.equal(say({ type: "raid", raider_count: 42 }), "raided with 42 viewers");
    assert.equal(say({ type: "raid" }), "raided");
    assert.equal(say({ type: "channel_points", alert_name: "Hydrate" }), "redeemed Hydrate");
    assert.equal(say({ type: "streak", streak_count: 5 }), "watched 5 streams in a row");
    assert.equal(say({ type: "hype_train_progress", hype_train_level: 3 }), "Hype train level 3");
    assert.equal(say({ message: "hi" }), "");
    const feed = { value: { text: "{username} {what_happened}" } };
    const item = C.buildItem(feed, { type: "raid", username: "Mia", raider_count: 1 }, false);
    assert.equal(item.text, "Mia raided with 1 viewer");
    assert.ok(!("what_happened" in item));
    assert.equal(C.buildItem(feed, { type: "raid", username: "Mia", what_happened: "waved" }, false).text, "Mia waved", "an event's own field wins");
    assert.equal(C.actionText({ text: "{username}: {what_happened}" }, item, { type: "raid", username: "Mia", raider_count: 1 }), "Mia: raided with 1 viewer");
});

/* ------------------------------------------------------------------ payload helpers */

test("get: nested paths, list indexes, and a key that itself has dots wins", () => {
    const obj = { user: { name: "Ann", tags: ["a", "b"] }, "user.name": "Literal", zero: 0 };
    assert.equal(C.get(obj, "user.name"), "Literal");
    assert.equal(C.get({ user: { name: "Ann" } }, "user.name"), "Ann");
    assert.equal(C.get(obj, "user.tags.1"), "b");
    assert.equal(C.get(obj, "zero"), 0);
    assert.equal(C.get(obj, "user.missing.deeper"), undefined);
    assert.equal(C.get(obj, ""), undefined);
    assert.equal(C.get(obj, null), undefined);
    assert.equal(C.get(null, "a"), undefined);
    assert.equal(C.get("hello", "length"), 5, "strings can be walked too");
});

test("text: lists of plain values joined, objects as JSON, null as empty", () => {
    assert.equal(C.text(null), "");
    assert.equal(C.text(undefined), "");
    assert.equal(C.text(0), "0");
    assert.equal(C.text(false), "false");
    assert.equal(C.text(["a", 1, null]), "a, 1, ");
    assert.equal(C.text([{ a: 1 }]), '[{"a":1}]');
    assert.equal(C.text({ a: [1, 2] }), '{"a":[1,2]}');
    const loop = {};
    loop.self = loop;
    assert.equal(C.text(loop), "[object Object]", "a circular object doesn't throw");
});

test("list: comma or newline separated, trimmed, lowercased, blanks dropped", () => {
    assert.deepEqual(C.list(" Ann, BOB\n\n carl ,,"), ["ann", "bob", "carl"]);
    assert.deepEqual(C.list(""), []);
    assert.deepEqual(C.list(null), []);
    assert.deepEqual(C.list(42), ["42"]);
});

test("alertType: platform names map to the editor's alert kinds", () => {
    const cases = [["CHEER", "bit"], ["channel_points", "point"], ["hype_train_end", "hype_train"],
        ["hype_train_level", "hype_train"], ["tip", "donation"],
        ["subscription", "sub"], ["gift_sub", "giftsub"], ["giftsubs", "giftsub"], ["follower", "follow"], ["raid", "raid"]];
    for (const [raw, want] of cases) { assert.equal(C.alertType({ type: raw }), want, raw); }
    assert.equal(C.alertType({ alerttype: "Tip" }), "donation", "the old alerttype key");
    assert.equal(C.alertType({ alert_type: "sub", type: "cheer" }), "sub", "alert_type beats type");
    assert.equal(C.alertType({}), "");
    assert.equal(C.alertType(null), "");
    assert.equal(C.alertType("cheer"), "");
});

test("alertKinds: alert_types plus alert_type, lowercased, without 'any' or repeats", () => {
    assert.deepEqual(C.alertKinds({ alert_types: [" Sub ", "sub", "ANY", "", null, "raid"], alert_type: "Raid" }), ["sub", "raid"]);
    assert.deepEqual(C.alertKinds({ alert_type: "follow" }), ["follow"]);
    assert.deepEqual(C.alertKinds({ alert_types: "sub", alert_type: "any" }), [], "a non-list alert_types is ignored");
    assert.deepEqual(C.alertKinds({}), []);
});

test("normalizeSubTier: Twitch tier codes, prime and plain numbers", () => {
    const cases = [["1000", 1], [2000, 2], ["3000", 3], [1500, 1], ["prime", 1], ["Prime", 1], [2, 2], ["3", 3],
        [0, 0], [5, 5], ["abc", null], ["", null], [null, null], [undefined, null]];
    for (const [raw, want] of cases) { assert.equal(C.normalizeSubTier(raw), want, String(raw)); }
});

test("tierMatches: 'any' or no tier passes; otherwise tiers compare after normalizing", () => {
    assert.equal(C.tierMatches("any", undefined), true);
    assert.equal(C.tierMatches("", "1000"), true);
    assert.equal(C.tierMatches(null, "1000"), true);
    assert.equal(C.tierMatches("2", "2000"), true);
    assert.equal(C.tierMatches("2000", 2), true);
    assert.equal(C.tierMatches("1", "prime"), true);
    assert.equal(C.tierMatches("3", "1000"), false);
    assert.equal(C.tierMatches("3", undefined), false, "a tier check fails when the event has no tier");
    assert.equal(C.tierMatches("gold", "1000"), true, "a tier the filter can't read lets everything through");
});

test("isAlertPayload: by event name when given, else by the payload's alert fields", () => {
    assert.equal(C.isAlertPayload({}, "next_alert"), true);
    assert.equal(C.isAlertPayload({}, "instant_alert"), true);
    assert.equal(C.isAlertPayload({ type: "cheer" }, "chat_message"), false);
    assert.equal(C.isAlertPayload({ type: "cheer" }), true);
    assert.equal(C.isAlertPayload({ alerttype: "x" }), true);
    assert.equal(C.isAlertPayload({ tier: 0 }), true);
    assert.equal(C.isAlertPayload({ tier: "" }), false);
    assert.equal(C.isAlertPayload({ username: "a" }), false);
    assert.equal(C.isAlertPayload(null), false);
    assert.equal(C.isAlertPayload("text"), false);
});

/* ------------------------------------------------------------------ rule */

test("rule: every operator", () => {
    const p = { n: 15, s: "Hello World", list: ["Red", "blue"], empty: "", none: null, arr0: [], zero: 0 };
    const r = (field, op, value) => C.rule({ field, op, value }, p);
    assert.equal(r("n", "eq", "15.0"), true, "numbers compare as numbers");
    assert.equal(r("s", "eq", "hello world"), true, "text ignores case");
    assert.equal(r("s", undefined, "hello world"), true, "eq is the default");
    assert.equal(r("n", "ne", "16"), true);
    assert.equal(r("s", "ne", "HELLO WORLD"), false);
    assert.equal(r("s", "contains", "lo wo"), true);
    assert.equal(r("list", "contains", "RED"), true, "a list contains a whole entry");
    assert.equal(r("list", "contains", "re"), false, "not part of one");
    assert.equal(r("s", "not_contains", "xyz"), true);
    assert.equal(r("list", "not_contains", "blue"), false);
    assert.equal(r("s", "starts_with", "hel"), true);
    assert.equal(r("s", "ends_with", "WORLD"), true);
    assert.equal(r("s", "ends_with", ""), true);
    assert.equal(r("s", "regex", "^h.*d$"), true);
    assert.equal(r("s", "regex", "(unclosed"), false, "a broken pattern fails instead of throwing");
    assert.equal(r("n", "gt", "14"), true);
    assert.equal(r("n", "gt", "15"), false);
    assert.equal(r("n", "gte", "15"), true);
    assert.equal(r("n", "lt", "16"), true);
    assert.equal(r("n", "lte", "15"), true);
    assert.equal(r("s", "gt", "1"), false, "text is never greater than a number");
    assert.equal(r("none", "lt", "5"), false, "a missing value is not less than anything");
    assert.equal(r("n", "between", "10,20"), true);
    assert.equal(r("n", "between", "15,15"), true);
    assert.equal(r("n", "between", "20,10"), true, "the two numbers work in either order");
    assert.equal(r("n", "between", "10"), false);
    assert.equal(r("none", "between", "0,20"), false);
    assert.equal(r("s", "in_list", "foo, HELLO WORLD"), true);
    assert.equal(r("s", "not_in_list", "foo, bar"), true);
    assert.equal(r("empty", "empty"), true);
    assert.equal(r("none", "empty"), true);
    assert.equal(r("missing", "empty"), true);
    assert.equal(r("arr0", "empty"), true);
    assert.equal(r("zero", "empty"), false, "0 is a value");
    assert.equal(r("zero", "not_empty"), true);
    assert.equal(r("s", "made_up_op", "x"), true, "an unknown operator lets the event through");
});

test("rule: eq with a blank value only matches blank", () => {
    assert.equal(C.rule({ field: "a", op: "eq", value: null }, { a: "" }), true);
    assert.equal(C.rule({ field: "a", op: "eq", value: "" }, { a: "0" }), false);
    assert.equal(C.rule({ field: "a", op: "eq", value: "0" }, { a: 0 }), true);
    assert.equal(C.rule({ field: "a", op: "eq", value: "true" }, { a: true }), true);
});

/* ------------------------------------------------------------------ filterPasses */

test("filterPasses: all rules must pass, or any one with match 'any'", () => {
    const rules = [{ field: "n", op: "gt", value: "10" }, { field: "s", op: "eq", value: "x" }];
    assert.equal(C.filterPasses({ rules }, { n: 11, s: "x" }), true);
    assert.equal(C.filterPasses({ rules }, { n: 11, s: "y" }), false);
    assert.equal(C.filterPasses({ rules, match: "any" }, { n: 11, s: "y" }), true);
    assert.equal(C.filterPasses({ rules, match: "any" }, { n: 1, s: "y" }), false);
    assert.equal(C.filterPasses({ rules: [] }, {}), true);
    assert.equal(C.filterPasses(null, null), true, "no filters, no payload: passes");
});

test("filterPasses: allow and block lists by username, any case", () => {
    const f = { users_allow: "Ann, bob", users_block: "BOB" };
    assert.equal(C.filterPasses(f, { username: "ANN" }), true);
    assert.equal(C.filterPasses(f, { username: "bob" }), false, "blocked wins");
    assert.equal(C.filterPasses(f, { username: "carl" }), false, "not on the allow list");
    assert.equal(C.filterPasses({ users_block: "nightbot\nstreamelements" }, { username: "StreamElements" }), false);
    assert.equal(C.filterPasses({ users_block: "nightbot" }, {}), true);
});

test("filterPasses: alert kind and tier checks only apply to alerts", () => {
    const f = { alert_type: "sub", tier: "2" };
    assert.equal(C.filterPasses(f, { type: "subscription", tier: "2000" }), true);
    assert.equal(C.filterPasses(f, { type: "sub", tier: "1000" }), false);
    assert.equal(C.filterPasses(f, { type: "raid" }), false);
    assert.equal(C.filterPasses(f, { username: "a" }), true, "not an alert (no kind or tier): those checks are skipped");
    assert.equal(C.filterPasses(f, { type: "raid" }, null, "giveaway_winner"), true, "named non-alert event: skipped");
    assert.equal(C.filterPasses(f, { type: "raid" }, null, "next_alert"), false);
});

test("filterPasses: skip_first lets the first N through only after they've been counted", () => {
    const state = {};
    const f = { skip_first: 2 };
    withNow(1000, () => {
        assert.deepEqual([1, 2, 3, 4].map(() => C.filterPasses(f, {}, state)), [false, false, true, true]);
    });
    assert.equal(state.seen, 2);
    assert.equal(C.filterPasses(f, {}), true, "without state there is no memory");
});

test("filterPasses: events that fail a check don't use up skip_first", () => {
    const state = {};
    const f = { skip_first: 1, rules: [{ field: "ok", op: "eq", value: "yes" }] };
    withNow(0, () => {
        assert.equal(C.filterPasses(f, { ok: "no" }, state), false);
        assert.equal(state.seen, undefined);
        assert.equal(C.filterPasses(f, { ok: "yes" }, state), false, "skipped");
        assert.equal(C.filterPasses(f, { ok: "yes" }, state), true);
    });
});

test("filterPasses: cooldown_ms waits after the last event that passed", () => {
    const state = {};
    const f = { cooldown_ms: 1000 };
    withNow(10_000, (tick) => {
        assert.equal(C.filterPasses(f, {}, state), true);
        tick(999);
        assert.equal(C.filterPasses(f, {}, state), false);
        tick(1);
        assert.equal(C.filterPasses(f, {}, state), true);
        tick(500);
        assert.equal(C.filterPasses(f, {}, state), false, "the cooldown restarted at the last pass");
    });
});

test("filterPasses: max_per_minute is a rolling 60 second window", () => {
    const state = {};
    const f = { max_per_minute: 2 };
    withNow(0, (tick) => {
        assert.equal(C.filterPasses(f, {}, state), true);
        tick(10_000);
        assert.equal(C.filterPasses(f, {}, state), true);
        tick(10_000);
        assert.equal(C.filterPasses(f, {}, state), false);
        tick(40_000);
        assert.equal(C.filterPasses(f, {}, state), true, "the first one is a minute old now");
        assert.equal(C.filterPasses(f, {}, state), false);
    });
    assert.equal(state.stamps.length, 2);
});

test("filterPasses: dedupe_ms drops the same payload within the window", () => {
    const state = {};
    const f = { dedupe_ms: 5000 };
    withNow(1_700_000_000_000, (tick) => {
        assert.equal(C.filterPasses(f, { username: "a", n: 1 }, state), true);
        assert.equal(C.filterPasses(f, { username: "a", n: 1 }, state), false);
        assert.equal(C.filterPasses(f, { username: "a", n: 2 }, state), true, "a different payload");
        tick(5000);
        assert.equal(C.filterPasses(f, { username: "a", n: 1 }, state), true);
    });
});

test("filterReport: tier line only for alerts; blank values read naturally", () => {
    const report = C.filterReport({ tier: "2", rules: [{ field: "msg", op: "contains", value: null }, { field: "x", op: "not_empty" }], users_allow: "ann" },
        { tier: "2000", msg: "hi", x: "1", username: "Ann" });
    assert.deepEqual(report.map((r) => r.check), ["tier is 2", "msg contains ", "x is not empty", "user is allowed"]);
    assert.deepEqual(report.map((r) => r.ok), [true, true, true, true]);
    assert.equal(report[1].got, "hi");
    assert.equal(report[1].rule, true);
    assert.deepEqual(C.filterReport({ tier: "2" }, { username: "a" }, "chat_message"), [], "not an alert: no tier line");
    assert.equal(C.filterReport({ rules: [{ field: "a", op: "weird", value: 1 }] }, {})[0].check, "a weird 1");
    assert.deepEqual(C.filterReport(null, null), []);
});

/* ------------------------------------------------------------------ text modifiers and render */

test("mod: number formats", () => {
    const cases = [
        [1234.5, "number", "1,234.5"], ["abc", "number", "abc"],
        [2.5, "int", "3"], ["2.4", "int", "2"],
        [3.14159, "decimals:2", "3.14"], [3, "decimals", "3"], [3, "decimals:x", "3"],
        [0.256, "percent", "25.6%"], [1, "percent", "100%"],
        [999, "compact", "999"], [1500, "compact", "1.5K"], [2000, "compact", "2K"], [-1500, "compact", "-1.5K"],
        [2_500_000, "compact", "2.5M"], [3e9, "compact", "3B"], ["x", "compact", "x"],
        [59, "duration", "0:59"], [61, "duration", "1:01"], [600, "duration", "10:00"], [3661, "duration", "1:01:01"],
        [10800, "duration", "3:00:00"], [-5, "duration", "0:00"], [90.9, "duration", "1:30"],
    ];
    for (const [value, m, want] of cases) { assert.equal(C.mod(value, m), want, `${value}|${m}`); }
});

test("mod: ordinals", () => {
    const cases = [[1, "1st"], [2, "2nd"], [3, "3rd"], [4, "4th"], [11, "11th"], [12, "12th"], [13, "13th"], [21, "21st"],
        [22, "22nd"], [101, "101st"], [111, "111th"], [112, "112th"], [0, "0th"], [-1, "-1st"], [2.6, "3rd"], ["x", "x"]];
    for (const [value, want] of cases) { assert.equal(C.mod(value, "ordinal"), want, String(value)); }
});

test("mod: text cases, trim, truncate, default and plural", () => {
    assert.equal(C.mod("Hello", "upper"), "HELLO");
    assert.equal(C.mod("Hello", "LOWER"), "hello", "modifier names ignore case");
    assert.equal(C.mod("hELLO wORLD", "title"), "Hello World");
    assert.equal(C.mod("  x  ", "trim"), "x");
    assert.equal(C.mod("abcdefgh", "truncate:5"), "abcd…");
    assert.equal(C.mod("abcde", "truncate:5"), "abcde");
    assert.equal(C.mod("abc", "truncate:0"), "abc");
    assert.equal(C.mod("", "default:nobody"), "nobody");
    assert.equal(C.mod("x", "default:nobody"), "x");
    assert.equal(C.mod("", "default:a:b"), "a:b", "only the first colon splits");
    assert.equal(C.mod(1, "plural:point"), "1 point");
    assert.equal(C.mod(3, "plural:point"), "3 points");
    assert.equal(C.mod(-1, "plural:life,lives"), "-1 life");
    assert.equal(C.mod(2, "plural:life, lives"), "2 lives");
    assert.equal(C.mod(1500, "plural:bit"), "1,500 bits");
    assert.equal(C.mod("many", "plural:x"), "many");
    assert.equal(C.mod("x", "nonsense"), "x");
    assert.equal(C.mod(null, "upper"), "");
});

test("mod: lists join, count, or turn into text for other modifiers", () => {
    assert.equal(C.mod(["a", "b"], "join"), "a, b");
    assert.equal(C.mod(["a", "b"], "join: & "), "a & b");
    assert.equal(C.mod(["a", "b", "c"], "count"), "3");
    assert.equal(C.mod([], "count"), "0");
    assert.equal(C.mod(["a", "b"], "upper"), "A, B");
    assert.equal(C.mod("a,b,c", "count"), "3", "text counts its commas");
    assert.equal(C.mod("", "count"), "0");
    assert.equal(C.mod("a, b", "join"), "a, b");
});

test("render: fields, nested fields and chained modifiers", () => {
    const data = { username: "ann", amount: 1500, user: { name: "Ann", meta: { a: 1 } }, names: ["x", "y"], zero: 0 };
    assert.equal(C.render("{username|title} gave {amount|compact}", data), "Ann gave 1.5K");
    assert.equal(C.render("{ user.name |upper}", data), "ANN", "spaces around the field name are fine");
    assert.equal(C.render("{missing|default:someone}", data), "someone");
    assert.equal(C.render("{missing}", data), "");
    assert.equal(C.render("{zero}", data), "0");
    assert.equal(C.render("{user.meta}", data), '{"a":1}');
    assert.equal(C.render("{names}", data), "x, y");
    assert.equal(C.render("{names|join:/}", data), "x/y");
    assert.equal(C.render("{names|count|ordinal}", data), "2nd");
    assert.equal(C.render("{username|}", data), "ann", "an empty modifier is skipped");
    assert.equal(C.render("{} and {{username}}", data), "{} and {ann}", "only {name} is a field");
    assert.equal(C.render(null, data), "");
    assert.equal(C.render("{username}", null), "");
});

/* ------------------------------------------------------------------ formula language */

test("tokenize: numbers, fields, text, words and operators with their positions", () => {
    const toks = C.tokenize("{a.b} >= 1.5 and \"x y\" × .5");
    assert.deepEqual(toks.map((t) => [t.t, t.v, t.p, t.e]), [
        ["field", "a.b", 0, 5], ["op", ">=", 6, 8], ["num", 1.5, 9, 12], ["and", "and", 13, 16],
        ["str", "x y", 17, 22], ["op", "*", 23, 24], ["num", 0.5, 25, 27], ["end", "", 27, 27],
    ]);
    assert.deepEqual(C.tokenize("1 == 2 <> 3 ÷ 4").filter((t) => t.t === "op").map((t) => t.v), ["=", "!=", "/"]);
    assert.deepEqual(C.tokenize("ROUND( TRUE ,").map((t) => t.t), ["name", "(", "true", ",", "end"]);
    assert.deepEqual(C.tokenize("'single'").map((t) => t.v), ["single", ""]);
    assert.deepEqual(C.tokenize(null).map((t) => t.t), ["end"]);
});

test("tokenize: errors carry a message and position", () => {
    const err = (src) => { try { C.tokenize(src); } catch (e) { return [e.message, e.pos]; } return null; };
    assert.deepEqual(err("1 + ."), ["This number isn't valid.", 4]);
    assert.deepEqual(err("2 * {a"), ["A field is missing its closing }.", 4]);
    assert.deepEqual(err("{a b}"), ["Field names use letters, numbers, _ and dots, like {gift_qty}.", 0]);
    assert.deepEqual(err("'abc"), ["Text is missing its closing quote.", 0]);
    assert.deepEqual(err("1 @ 2"), ['"@" can\'t be used in a formula.', 2]);
});

test("compile: parse errors for function calls and stray tokens", () => {
    const err = (src) => { const c = C.compile(src); return [c.ok, c.error, c.pos]; };
    assert.deepEqual(err("round 2"), [false, "round needs ( after it.", 6]);
    assert.deepEqual(err("abs()"), [false, "abs takes 1 value.", 0]);
    assert.deepEqual(err("clamp(1, 2)"), [false, "clamp takes 3 values.", 0]);
    assert.deepEqual(err("pick({a}, else 2)"), [false, "Write else:value in pick.", 15]);
    assert.deepEqual(err("max(1, 2"), [false, "max( is missing its closing ).", 8]);
    assert.deepEqual(err("1 2"), [false, 'Unexpected "2".', 2]);
    assert.deepEqual(err("1 + )"), [false, 'Unexpected ")".', 4]);
    assert.deepEqual(err("not"), [false, "The formula ends too early.", 3]);
    assert.deepEqual(err("   "), [true, "", -1], "blank is fine (no value)");
});

test("compile: results are cached by source text", () => {
    const a = C.compile("{x} + 1");
    assert.equal(C.compile("{x} + 1"), a);
    assert.notEqual(C.compile("{x} + 2"), a);
    assert.equal(C.compile(null), C.compile(""), "null is the empty formula");
    assert.equal(a.tree.k, "bin");
});

test("fields: every field once, in order, including inside pick and if", () => {
    assert.deepEqual(C.fields("if({a} > {b}, pick({c}, {d}:{e}, else:{a}), -{f})"), ["a", "b", "c", "d", "e", "f"]);
    assert.deepEqual(C.fields("not {x} and {y.z}"), ["x", "y.z"]);
    assert.deepEqual(C.fields("1 +"), [], "a broken formula has none");
    assert.deepEqual(C.fields(""), []);
});

test("run: text joins with +, comparisons and booleans", () => {
    const v = (src, ctx = {}) => C.run(src, ctx).value;
    assert.equal(v('"a" + 1'), "a1");
    assert.equal(v('"2" + 3'), 5, "numeric text adds as numbers");
    assert.equal(v("{missing} + {missing2}"), 0, "two blanks add as numbers");
    assert.equal(v('{name} = "ANN"', { name: "ann" }), true);
    assert.equal(v("{flag} = true", { flag: "yes" }), true);
    assert.equal(v("{flag} = false", { flag: "0" }), true);
    assert.equal(v("not 0"), true);
    assert.equal(v("0.1 + 0.2"), 0.3, "float noise is rounded away");
    assert.equal(v("len({list})", { list: [1, 2, 3] }), 3);
    assert.equal(v("{list} * 2", { list: [1, 2, 3] }), 6, "a list field counts as its length");
    assert.equal(v("random(5, 5)"), 5);
    assert.equal(v("random(3.5, 3.7)"), 4, "no whole number between: the rounded-up low end");
    assert.equal(v("round(1.23456789, 9)"), 1.234568, "at most 6 decimals");
    assert.equal(v("round(-1.5)"), -1);
    assert.deepEqual(C.run("", {}), { ok: true, value: "", error: "", pos: -1, steps: [] });
});

test("run: random uses the given source, else Math.random", () => {
    assert.equal(withRandom(0.5, () => C.run("randomf(0, 10)", {}).value), 5);
    assert.equal(C.run("random(10, 1)", {}, { random: () => 0 }).value, 1, "the ends may come in either order");
});

test("runNumber, runBool, num and truthy", () => {
    assert.equal(C.runNumber("{a} * 2", { a: "3" }), 6);
    assert.equal(C.runNumber("1 +", {}), 0, "a broken formula is 0");
    assert.equal(C.runNumber('"abc"', {}), 0);
    assert.equal(C.runBool("", {}), true, "no condition passes");
    assert.equal(C.runBool("   ", {}), true);
    assert.equal(C.runBool(null, {}), true);
    assert.equal(C.runBool("{n} > 3", { n: 4 }), true);
    assert.equal(C.runBool("{n} > 3", { n: 2 }), false);
    assert.equal(C.runBool("1 +", {}), false, "a broken condition fails");
    assert.equal(C.runBool('"no"', {}), false);
    for (const [v, want] of [[5, 5], ["5", 5], ["", 0], [null, 0], ["x", 0], [true, 1], [false, 0], [Infinity, 0], [NaN, 0]]) {
        assert.equal(C.num(v), want, String(v));
    }
    for (const [v, want] of [[true, true], [0, false], [2, true], ["", false], [" NO ", false], ["false", false], ["0", false], ["off", true], [null, false]]) {
        assert.equal(C.truthy(v), want, String(v));
    }
});

/* ------------------------------------------------------------------ feed items */

test("buildItem: a bare {field} formula has no value when the event lacks the field", () => {
    const feed = { value: { number: "{ bpm }", fallback: "--" } };
    const none = C.buildItem(feed, { username: "" });
    assert.equal(none.value, "");
    assert.equal(none.text, "--");
    assert.equal(C.buildItem(feed, { bpm: [] }).value, "");
    assert.equal(C.buildItem(feed, { bpm: 72 }).value, 72);
    assert.equal(C.buildItem({ value: { number: "{bpm} + 0" } }, {}).value, 0, "anything more counts a missing field as 0");
});

test("buildItem: min, max and round shape the value; text shows the rounded decimals", () => {
    const item = C.buildItem({ value: { min: "1", max: 10, round: 1 } }, { amount: 0.04 }, true);
    assert.equal(item.value, 1);
    assert.equal(item.text, "1.0");
    assert.equal(item.shown, "1.0");
    assert.equal(C.buildItem({ value: { max: "x", min: "" } }, { amount: 99 }).value, 99, "unreadable limits are ignored");
    assert.equal(C.buildItem({ value: { round: 7 } }, { amount: 1.123456789 }).value, 1.123457, "at most 6 decimals");
});

test("buildItem: username from the first text key, value from the first value key", () => {
    const item = C.buildItem({}, { message: "hi", label: "L", quantity: "4", total: 9 });
    assert.equal(item.username, "hi");
    assert.equal(item.value, 4);
    assert.equal(item.text, "hi");
    assert.equal(C.buildItem({}, { username: ["a", "b"] }).username, "a, b");
    assert.equal(C.buildItem({}, { amount: "lots" }).value, "lots", "a non-number value is kept as text");
    const prim = C.buildItem(null, 7, true);
    assert.equal(prim.value, 7, "a plain value becomes {value}");
    assert.equal(prim.text, "7");
    assert.equal(C.buildItem({}, {}).text, "");
    assert.equal(C.buildItem({ value: {} }, { value: 3 }).text, "3", "no name: the value is the text");
});

test("buildItem: custom text sees the event's raw alert_type and tier", () => {
    const item = C.buildItem({ value: { text: "{alert_type} {tier} {value}" } }, { type: "bits_use", alert_type: "cheer", tier: "1000", amount: 5 });
    assert.equal(item.alert_type, "bit");
    assert.equal(item.tier, 1);
    assert.equal(item.text, "cheer 1000 5");
    assert.equal(item.custom_text, true);
    assert.equal(C.buildItem({ value: { text: "{alert_type}" } }, { type: "cheer" }).text, "bit", "no raw alert_type: the normalized one");
    const instant = { type: "cheer", alert_type: "cheer" };  // alert_payloads.py only repeats the type
    assert.equal(C.buildItem({ value: { text: "{alert_type}" } }, instant).text, "bit");
    assert.equal(C.actionText({ text: "{alert_type}" }, C.buildItem({}, instant), instant), "bit");
});

test("buildItem: does not change the payload it was given", () => {
    const payload = { type: "cheer", tier: "2000", amount: 3 };
    C.buildItem({ value: { number: "{amount} * 2" } }, payload);
    assert.deepEqual(payload, { type: "cheer", tier: "2000", amount: 3 });
});

test("randomAmount: whole numbers include both ends; decimals round when asked", () => {
    withRandom(0, () => {
        assert.equal(C.randomAmount({ amount: "random_int", min: 3, max: 7 }), 3);
        assert.equal(C.randomAmount({ amount: "random_int", min: 7, max: 3 }), 3, "the ends may come in either order");
        assert.equal(C.randomAmount({ amount: "random_int", min: "2.9", max: null }), 2, "no max: the min");
        assert.equal(C.randomAmount({ amount: "random_float", min: 1, max: "" }), 1);
    });
    withRandom(0.999, () => {
        assert.equal(C.randomAmount({ amount: "random_int", min: 3, max: 7 }), 7);
        assert.equal(C.randomAmount({ amount: "random_float", min: 0, max: 1, decimals: "2" }), 1);
    });
    withRandom(0.3333, () => {
        assert.ok(Math.abs(C.randomAmount({ amount: "random_float", min: 0, max: 3 }) - 0.9999) < 1e-9, "no decimals: not rounded");
        assert.equal(C.randomAmount({ amount: "random_float", min: 0, max: 3, decimals: 0 }), 1);
        assert.equal(C.randomAmount({ amount: "random_float", min: 0, max: 3, decimals: -1 }), 0.9999, "negative decimals: not rounded");
    });
});

test("actionAmount: units multiply any amount; blank stays blank", () => {
    assert.equal(C.actionAmount({ unit: "h" }, { value: 2 }), 7200);
    assert.equal(C.actionAmount({ unit: "s" }, { value: 2 }), 2);
    assert.equal(C.actionAmount({ unit: "days" }, { value: 2 }), 2, "an unknown unit is 1");
    assert.equal(C.actionAmount({ unit: "min" }, { value: "" }), "");
    assert.equal(C.actionAmount({ unit: "min" }, { value: null }), null);
    assert.equal(C.actionAmount(null, { value: 4 }), 4);
    assert.equal(C.actionAmount({ amount: "fixed", fixed: "abc" }, { value: 4 }), 0);
    assert.equal(C.actionAmount({ amount: "source" }, {}, { source: () => 0 }), 0, "a live 0 is a real value");
    assert.equal(C.actionAmount({ amount: "source", fallback: 2 }, {}, { source: "not a function" }), 2);
});

test("actionText: payload fields beat item fields; {value} prefers the shown value", () => {
    assert.equal(C.actionText({ text: "{username}: {value}" }, { username: "item", value: 3 }, null), "item: 3");
    assert.equal(C.actionText({ text: "{value}" }, { value: 3, shown: "3.00" }, { value: 99 }), "3.00");
    assert.equal(C.actionText({ text: "{value}" }, null, null), "");
    assert.equal(C.actionText(null, {}, {}), null);
    assert.equal(C.actionText({ text: 0 }, {}, {}), "0", "a non-blank, non-string text renders");
});

test("splitRows: one row per entry, merged over the payload", () => {
    const feed = { value: { split_field: "data.winners" } };
    const payload = { event: "draw", data: { winners: [{ username: "a", prize: 1 }, "b", null] } };
    const rows = C.splitRows(feed, payload);
    assert.equal(rows.length, 3);
    assert.deepEqual([rows[0].username, rows[0].prize, rows[0].event], ["a", 1, "draw"]);
    assert.deepEqual([rows[1].username, rows[1].item], ["b", "b"]);
    assert.deepEqual([rows[2].username, rows[2].item], ["null", null]);
    assert.equal(C.splitRows(feed, payload, true)[0], payload, "value kinds don't split");
    assert.equal(C.splitRows(feed, { data: { winners: "x" } }).length, 1, "not a list: the payload");
    assert.deepEqual(C.splitRows(feed, { data: { winners: [] } }), [], "an empty list fires nothing");
    assert.equal(C.splitRows(null, payload)[0], payload);
});

/* ------------------------------------------------------------------ upgradeFeed */

test("upgradeFeed: v2 feeds, feeds with actions and non-objects come back as they are", () => {
    const v2 = { v: 2, value: {} };
    assert.equal(C.upgradeFeed(v2), v2);
    const withActions = { actions: [] };
    assert.equal(C.upgradeFeed(withActions), withActions);
    assert.equal(C.upgradeFeed(null), null);
    assert.equal(C.upgradeFeed("x"), "x");
});

test("upgradeFeed: mapping becomes the Value step and the target one action", () => {
    const old = { id: "f1", enabled: true, source: { kind: "event" }, filters: { a: 1 },
        mapping: { template: "Thanks {username}!", text_field: "user_name", value_field: "bits", decimals: "2", fallback: "-", split_field: "rows" },
        target: { id: "set_text", options: { el: "t" } } };
    const up = C.upgradeFeed(old);
    assert.deepEqual(up, {
        id: "f1", enabled: true, source: { kind: "event" }, filters: { a: 1 }, v: 2,
        value: { number: "{bits}", text: "Thanks {user_name}!", split_field: "rows", round: 2, min: "", max: "", fallback: "-" },
        actions: [{ target: "set_text", options: { el: "t" }, amount: "result", fixed: 1, unit: "", when: "" }],
    });
    assert.notEqual(up.actions[0].options, old.target.options, "options are copied");
    assert.ok(old.mapping && old.target, "the old feed is left alone");
});

test("upgradeFeed: text field, prefix and suffix without a template", () => {
    assert.equal(C.upgradeFeed({ mapping: { text_field: "msg" } }).value.text, "{msg}");
    assert.equal(C.upgradeFeed({ mapping: { prefix: "> " } }).value.text, "> {username}");
    assert.equal(C.upgradeFeed({ mapping: { suffix: " bits", value_field: "amount" } }).value.text, "{value} bits");
    assert.equal(C.upgradeFeed({ mapping: { value_field: "value" } }).value.number, "", "value is already the default");
    assert.equal(C.upgradeFeed({ mapping: { decimals: "x" } }).value.round, 0);
    assert.equal(C.upgradeFeed({ mapping: {} }).value.round, "");
    assert.deepEqual(C.upgradeFeed({}).actions, [], "no target, no action");
});

test("upgradeFeed: subathon_add turns seconds and per-amount into a formula", () => {
    const up = C.upgradeFeed({ target: { id: "subathon_add", options: { seconds: 30, amount_field: "bits", per_amount: 0.5, other: 1 } } });
    assert.equal(up.value.number, "30 + {bits} * 0.5");
    assert.deepEqual(up.actions[0].options, { other: 1 });
    assert.equal(C.upgradeFeed({ target: { id: "subathon_add" } }).value.number, "60", "60 seconds by default");
    assert.equal(C.upgradeFeed({ target: { id: "subathon_add", options: { seconds: 0 } } }).value.number, "0");
    assert.equal(C.upgradeFeed({ target: { id: "subathon_add", options: { seconds: 0, amount_field: "n", per_amount: 1 / 3 } } }).value.number,
        "{n} * 0.333333");
});

test("upgradeFeed: train_add uses its amount field, else a fixed 1", () => {
    const withField = C.upgradeFeed({ target: { id: "train_add", options: { amount_field: "qty" } } });
    assert.equal(withField.value.number, "{qty}");
    assert.equal(withField.actions[0].amount, "result");
    assert.deepEqual(withField.actions[0].options, {});
    const fixed = C.upgradeFeed({ target: { id: "train_add" } });
    assert.deepEqual([fixed.actions[0].amount, fixed.actions[0].fixed], ["fixed", 1]);
});

test("twitchRequestId: unsafe characters become underscores", () => {
    assert.equal(C.twitchRequestId("my el!", "f.1"), "spore_tw_my_el__f_1");
    assert.equal(C.twitchRequestId(undefined, 7), "spore_tw_el_7");
});

/* ------------------------------------------------------------------ alerts as they really arrive */

/* A queued alert carries the fields of every kind; the ones it doesn't use are 0. */
const QUEUED = { amt_cheered: 0, gift_qty: 0, quantity: 0, raider_count: 0, streak_count: 0, donation_amount: 0 };

test("buildItem: the event's own number is the alert kind's, on both alert systems", () => {
    const cases = [
        ["follow", {}, ""], ["sub", { tier: 1 }, ""], ["resub", { cumulative_months: 12 }, ""],
        ["giftsub", { gift_qty: 5, quantity: 5 }, 5], ["bit", { amt_cheered: 100, quantity: 100 }, 100],
        ["donation", { amount: 7.5, donation_amount: 7.5 }, 7.5], ["raid", { raider_count: 20, quantity: 20 }, ""],
        ["streak", { streak_count: 5, channel_points_awarded: 450 }, ""], ["point", { point_cost: 500 }, ""],
    ];
    for (const [kind, fields, want] of cases) {
        assert.equal(C.buildItem({}, { alert_type: kind, username: "a", ...fields }).value, want, "instant " + kind);
        assert.equal(C.buildItem({}, { ...QUEUED, alert_type: kind, username: "a", ...fields }).value, want, "queued " + kind);
    }
    assert.equal(C.buildItem({}, { ...QUEUED, alert_type: "follow", value: 3 }).value, 3, "its own value field wins");
});

test("buildItem: a hype train's growing total is only an amount when the train ends", () => {
    const n = (type) => C.buildItem({}, { type, alert_type: type, total: 900, level: 2 }).value;
    assert.deepEqual([n("hype_train_start"), n("hype_train_progress"), n("hype_train_level"), n("hype_train_end")], ["", "", "", 900]);
});

test("buildItem: events that aren't alerts keep their first number", () => {
    assert.equal(C.buildItem({}, { type: "follower", total: 0, count: 4 }).value, 0);
    assert.equal(C.buildItem({}, { quantity: 2 }).value, 2);
});

test("rule: alert kind and tier compare by meaning", () => {
    const r = (field, op, value, payload) => C.rule({ field, op, value }, payload);
    assert.equal(r("alert_type", "eq", "bit", { alert_type: "cheer" }), true);
    assert.equal(r("alert_type", "ne", "bit", { alert_type: "bits" }), false);
    assert.equal(r("alert_type", "in_list", "sub, bit", { alert_type: "cheer" }), true);
    assert.equal(r("tier", "eq", "1000", { tier: 1 }), true);
    assert.equal(r("tier", "eq", "2", { tier: "2000" }), true);
    assert.equal(r("tier", "gte", "2000", { tier: 3 }), true);
    assert.equal(r("tier", "in_list", "2000, 3000", { tier: 1 }), false);
    assert.equal(r("tier", "eq", "gold", { tier: "Gold" }), true, "another event's own tier stays as it is");
    assert.equal(r("tier", "empty", "", { tier: "" }), true);
});

test("ignore repeats: two sends of the same thing count once", () => {
    const filters = { dedupe_ms: 60000 };
    const cheer = (n, extra) => ({ type: "cheer", alert_type: "cheer", username: "Ann", amt_cheered: 100, event_id: "e" + n,
        timestamp: 1000 + n, alert_id: "a" + n, queue_seq: n, ...extra });
    const state = {};
    assert.equal(C.filterPasses(filters, cheer(1), state, "instant_alert"), true);
    assert.equal(C.filterPasses(filters, cheer(2), state, "instant_alert"), false);
    assert.equal(C.filterPasses(filters, cheer(3, { amt_cheered: 50 }), state, "instant_alert"), true);
    const chat = (id) => ({ type: "chat", username: "Bo", message: "hi", id, twmsgid: id, event_id: id });
    assert.equal(C.filterPasses(filters, chat("m1"), state, "new-message"), true);
    assert.equal(C.filterPasses(filters, chat("m2"), state, "new-message"), false);
    assert.equal(C.filterPasses(filters, { id: "o1" }, state), true);
    assert.equal(C.filterPasses(filters, { id: "o2" }, state), true, "other events' ids tell them apart");
});

test("ignore repeats: what is too old to matter is forgotten", () => {
    const state = { recent: { old: Date.now() - 5000, fresh: Date.now() } };
    C.filterPasses({ dedupe_ms: 1000 }, { a: 1 }, state);
    assert.deepEqual(Object.keys(state.recent).sort(), ["fresh", '{"a":1}'].sort());
});

/* ------------------------------------------------------------------ lists of things with a name */

const OPTIONS = [{ id: "o1", name: "Red", votes: 3 }, { id: "o2", name: "Blue", votes: 1 }];

test("lists of objects read as their names", () => {
    assert.equal(C.text(OPTIONS), "Red, Blue");
    assert.equal(C.render("{options} / {options|join: or } / {options|count}", { options: OPTIONS }), "Red, Blue / Red or Blue / 2");
    assert.equal(C.text([{ username: "Ann", joined: 1 }, "Bo"]), "Ann, Bo");
    assert.equal(C.text([{ id: 1 }]), '[{"id":1}]', "nothing to call it by");
    assert.equal(C.rule({ field: "options", op: "contains", value: "blue" }, { options: OPTIONS }), true);
    assert.equal(C.rule({ field: "options", op: "not_contains", value: "green" }, { options: OPTIONS }), true);
});

test("splitRows: each entry's name is the row's name, unless it has one", () => {
    const feed = { value: { split_field: "options", text: "{username}: {votes}" } };
    const rows = C.splitRows(feed, { options: OPTIONS });
    assert.deepEqual(rows.map((row) => C.buildItem(feed, row).text), ["Red: 3", "Blue: 1"]);
    assert.equal(C.splitRows(feed, { username: "Host", options: OPTIONS })[0].username, "Host");
    assert.equal(C.splitRows(feed, { options: [{ username: "Ann", name: "x" }] })[0].username, "Ann");
});

test("wheel slices are as wide as their chance", () => {
    assert.deepEqual(C.wheelEdges([{}, { chance: 2 }, { chance: 1 }]), [0, 90, 270, 360]);
    assert.deepEqual(C.wheelEdges([{}, {}, {}]), [0, 120, 240, 360].map((v, i) => i / 3 * 360));
    assert.equal(C.wheelChances([{}, { chance: 1 }, null]), null, "an even wheel has no chances of its own");
    assert.deepEqual(C.wheelChances([{}, { chance: 4 }]), [1, 4]);
    assert.deepEqual(["", "x", 0, -3, 5000, "2.5"].map((chance) => C.wheelChance({ chance })), [1, 1, 0.1, 0.1, 1000, 2.5]);
});
