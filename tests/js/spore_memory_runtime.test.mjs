// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// What an overlay knows as soon as it loads (templates/_boilerplates/spore_data_runtime.js):
// "Latest ..." and "Top ..." live values, lists that fill from stored alerts, and rules that use
// the last stored alert.

import test from "node:test";
import assert from "node:assert/strict";
import { plain } from "./helpers/env.mjs";
import { setupRuntime as setup } from "./helpers/spore_runtime.mjs";

const NOW = Date.UTC(2027, 0, 2, 12);
const list = (attrs = "", id = "l") => '<div id="' + id + '" data-spore-type="list" data-spore-list-max="5" data-spore-list-remove="none" ' + attrs +
    '><div class="spore-list-rows"></div></div>';
const rule = (id, kinds, extra = {}) => Object.assign({
    id: "r_" + id + "_" + kinds.join(""), elementId: id, enabled: true, source: { kind: "event", events: ["instant_alert"] },
    filters: { alert_types: kinds, rules: [] }, value: { mode: "literal", text: "{username}" },
    actions: [{ target: "list_add", options: {} }], timing: { delay_ms: 0 }
}, extra);
const alert = (username, kind = "follow", ago = 60, more = {}) =>
    Object.assign({ username, alert_type: kind, alert_id: kind + username, timestamp: NOW / 1000 - ago }, more);

/* docs: path -> answer (a function is asked each time); `down`: the reads fail. */
function page(html, feeds, docs = {}) {
    const s = setup({ html });
    s.win.__sporeTemplateName = "tpl";
    s.clock.wallStart = NOW - s.clock.now;
    s.asked = [];
    s.down = false;
    s.hold = false;
    const emit = s.socket.emit;
    s.answer = () => { const w = s.waiting; s.waiting = []; w.forEach((f) => f()); };
    s.waiting = [];
    s.socket.emit = (ev, data, ...rest) => {
        const out = emit(ev, data, ...rest);
        if (ev === "set_data") { docs[data.path] = plain(data.data); }
        if (ev === "get_data") {
            s.asked.push(data.path);
            const doc = typeof docs[data.path] === "function" ? docs[data.path]() : docs[data.path];
            const go = () => s.socket._recv("get_data", s.down ? { request_id: data.request_id, error: "down" } : { request_id: data.request_id, data: doc === undefined ? null : doc });
            if (s.hold) { s.waiting.push(go); } else { go(); }
        }
        return out;
    };
    s.win.__sporeFeeds = feeds;
    s.rows = (id = "l") => [...s.doc.getElementById(id).querySelectorAll(".spore-list-row")].map((r) => r.textContent);
    s.text = (id) => s.doc.getElementById(id).textContent;
    s.sent = (name) => s.socket.emitted.filter((e) => e[0] === name);
    s.start = () => { s.win.sporeInitFeeds(); return s; };
    return s;
}
const RECENT = "statistics/recent/follow/200";

/* ------------------------------------------------------------------ lists */

test("a list fills with the last alerts its rule fits, newest on top, silently", () => {
    const s = page(list('data-spore-list-fill="3"'), [rule("l", ["follow"])],
        { [RECENT]: [alert("new"), alert("b", "follow", 90), alert("c", "follow", 100), alert("d", "follow", 110)] }).start();
    assert.deepEqual(s.rows(), ["new", "b", "c"]);
    assert.equal(s.sent("list_row_added").length, 0);
    assert.ok(!s.doc.querySelector(".spore-list-in-fade"));
    s.socket._recv("instant_alert", alert("live", "follow", 0));
    assert.deepEqual(s.rows(), ["live", "new", "b", "c"]);
});

test("new rows at the bottom: the newest old one is last", () => {
    const s = page(list('data-spore-list-fill="3" data-spore-list-newest="bottom"'), [rule("l", ["follow"])],
        { [RECENT]: [alert("new"), alert("old", "follow", 90)] }).start();
    assert.deepEqual(s.rows(), ["old", "new"]);
});

test("no setting, or 0: the list asks for nothing and starts empty, as before", () => {
    for (const attr of ["", 'data-spore-list-fill="0"']) {
        const s = page(list(attr), [rule("l", ["follow"])], { [RECENT]: [alert("new")] }).start();
        assert.deepEqual(s.rows(), []);
        assert.deepEqual(s.asked, []);
    }
});

test("a rule's own checks count, several rules mix by time, and the maximum holds", () => {
    const cheers = rule("l", ["bit"], { value: { mode: "literal", text: "{username} cheered {amt_cheered}" },
        filters: { alert_types: ["bit"], rules: [{ field: "amt_cheered", op: "gte", value: 100 }] } });
    const s = page(list('data-spore-list-fill="9"'), [rule("l", ["follow"]), cheers], {
        [RECENT]: [alert("a", "follow", 10), alert("c", "follow", 30), alert("e", "follow", 50), alert("f", "follow", 60), alert("g", "follow", 70)],
        "statistics/recent/bit/200": [alert("small", "bit", 5, { amt_cheered: 5 }), alert("b", "bit", 20, { amt_cheered: 500 })]
    }).start();
    assert.deepEqual(s.rows(), ["a", "b cheered 500", "c", "e", "f"]);
});

test("rows older than their lifetime stay away, and the others leave on time", () => {
    const s = page(list('data-spore-list-fill="5" data-spore-list-lifetime="60"'), [rule("l", ["follow"])],
        { [RECENT]: [alert("a", "follow", 20), alert("b", "follow", 50), alert("c", "follow", 61)] }).start();
    assert.deepEqual(s.rows(), ["a", "b"]);
    s.clock.tick(11000);
    assert.deepEqual(s.rows(), ["a"]);
    s.clock.tick(30000);
    assert.deepEqual(s.rows(), []);
});

test("an alert that comes while the answer is on its way is there once, above the older ones", () => {
    const s = page(list('data-spore-list-fill="5"'), [rule("l", ["follow"])], { [RECENT]: [alert("live", "follow", 0), alert("a")] });
    s.hold = true;
    s.start();
    s.socket._recv("instant_alert", alert("live", "follow", 0));
    s.answer();
    assert.deepEqual(s.rows(), ["live", "a"]);
});

test("an alert that was filled and plays later from the queue isn't added again", () => {
    const queued = rule("l", ["follow"], { source: { kind: "event", events: ["next_alert"] } });
    const s = page(list('data-spore-list-fill="5"'), [queued], { [RECENT]: [alert("waiting", "follow", 3)] }).start();
    s.socket._recv("next_alert", alert("waiting", "follow", 3));
    s.socket._recv("next_alert", alert("next", "follow", 0));
    assert.deepEqual(s.rows(), ["next", "waiting"]);
});

test("a cleared list stays cleared after a refresh, for what came before", () => {
    const docs = { [RECENT]: [alert("a")] };
    const s = page(list('data-spore-list-fill="5"'), [rule("l", ["follow"])], docs).start();
    s.win.sporeListClear("l");
    assert.deepEqual(docs["tpl/lists/l"], { cleared_at: NOW });
    docs[RECENT] = [alert("after", "follow", -5), alert("a")];
    const again = page(list('data-spore-list-fill="5"'), [rule("l", ["follow"])], docs).start();
    assert.deepEqual(again.rows(), ["after"]);
    const plainList = page(list(), [rule("l", ["follow"])], {}).start();
    plainList.win.sporeListClear("l");
    assert.equal(plainList.sent("set_data").length, 0, "a list that doesn't fill saves nothing");
});

test("a failed read is asked again when the connection is back, once", () => {
    const s = page(list('data-spore-list-fill="5"'), [rule("l", ["follow"])], { [RECENT]: [alert("a")] });
    s.down = true;
    s.start();
    assert.deepEqual(s.rows(), []);
    s.down = false;
    s.socket._recv("connect");
    assert.deepEqual(s.rows(), ["a"]);
    s.socket._recv("connect");
    assert.deepEqual(s.rows(), ["a"]);
});

test("a list rule that waits a moment fills at once, without the wait", () => {
    const s = page(list('data-spore-list-fill="5"'), [rule("l", ["follow"], { timing: { delay_ms: 5000 }, actions: [{ target: "list_add", delay_ms: 2000, options: {} }] })],
        { [RECENT]: [alert("a")] }).start();
    assert.deepEqual(s.rows(), ["a"]);
});

/* ------------------------------------------------------------------ "Use the last one" */

const label = (extra = {}) => rule("t", ["follow"], Object.assign({
    source: { kind: "event", events: ["instant_alert"], fill_last: true },
    actions: [{ target: "set_text", options: {} }, { target: "counter_increment", options: {} }, { target: "show", options: {} }]
}, extra));

test("a label shows the last alert it fits; what counts or plays doesn't run", () => {
    const s = page('<div id="t">Nobody yet</div>', [label()], { [RECENT]: [alert("Mia"), alert("Jo", "follow", 90)] });
    s.calls = [];
    s.win.sporeShow = () => s.calls.push("show");
    s.win.sporeCounterAdjust = () => s.calls.push("count");
    s.start();
    assert.equal(s.text("t"), "Mia");
    assert.deepEqual(s.calls, []);
});

test("without the setting, or with nothing stored, the label keeps its own text", () => {
    const off = page('<div id="t">Nobody yet</div>', [label({ source: { kind: "event", events: ["instant_alert"] } })], { [RECENT]: [alert("Mia")] }).start();
    assert.equal(off.text("t"), "Nobody yet");
    assert.deepEqual(off.asked, []);
    assert.equal(page('<div id="t">Nobody yet</div>', [label()], { [RECENT]: [] }).start().text("t"), "Nobody yet");
});

test("a live alert that came first wins; one the rule doesn't fit doesn't count", () => {
    const s = page('<div id="t"></div>', [label()], { [RECENT]: [alert("Mia")] });
    s.hold = true;
    s.start();
    s.socket._recv("instant_alert", alert("Live", "follow", 0));
    s.answer();
    assert.equal(s.text("t"), "Live");
    const other = page('<div id="t"></div>', [label()], { [RECENT]: [alert("Mia")] });
    other.hold = true;
    other.start();
    other.socket._recv("instant_alert", alert("Cheer", "bit", 0));
    other.answer();
    assert.equal(other.text("t"), "Mia");
});

/* ------------------------------------------------------------------ latest and top values */

const value = (source, more = {}) => ({
    id: "v", elementId: "t", enabled: true,
    source: { kind: "value", events: [], refresh_ms: 0, refresh_on: [], value: Object.assign({ kind: "data_source", source }, more) },
    filters: { rules: [] }, value: { mode: "literal", text: "{username} {amount|number}" }, actions: [{ target: "set_text", options: {} }], timing: { delay_ms: 0 }
});

test("Latest cheerer: name and amount at load, and again after a new cheer", () => {
    let who = { username: "Mia", amount: 500, timestamp: 1 };
    const s = page('<div id="t">-</div>', [value("latest.bit.username")], { "statistics/latest/bit": () => who }).start();
    assert.equal(s.text("t"), "Mia 500");
    who = { username: "Mia", amount: 1000, timestamp: 2 };
    s.socket._recv("instant_alert", alert("Mia", "bit", 0));
    s.clock.tick(1600);
    assert.equal(s.text("t"), "Mia 1,000");
});

test("Top gifter: the chosen period is asked for, this stream without one", () => {
    const week = page('<div id="t">-</div>', [value("top.gift_subs.username", { top_period: "week" })], { "statistics/top/gift_subs/week": { username: "Jo", amount: 25 } }).start();
    assert.equal(week.text("t"), "Jo 25");
    const odd = page('<div id="t">-</div>', [value("top.gift_subs.username", { top_period: "../x" })], {}).start();
    assert.ok(odd.asked.includes("statistics/top/gift_subs/session"));
});

test("nobody yet, or a failed read: the block keeps its own text", () => {
    assert.equal(page('<div id="t">Be the first</div>', [value("latest.raid.username")], { "statistics/latest/raid": null }).start().text("t"), "Be the first");
    const s = page('<div id="t">Be the first</div>', [value("latest.raid.username")], { "statistics/latest/raid": { username: "Mia", amount: 3 } });
    s.down = true;
    s.start();
    assert.equal(s.text("t"), "Be the first");
    s.down = false;
    s.socket._recv("connect");
    assert.equal(s.text("t"), "Mia 3");
});
