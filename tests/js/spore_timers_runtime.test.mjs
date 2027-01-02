// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Timers in templates/_boilerplates/spore_data_runtime.js: countdowns to a clock time or date,
// what happens at zero, and "Remember the time" (one saved state, several open copies).

import test from "node:test";
import assert from "node:assert/strict";
import { plain } from "./helpers/env.mjs";
import { setupRuntime as setup } from "./helpers/spore_runtime.mjs";

const HTML = '<span id="t" data-spore-type="timer" data-spore-timer-end-scene="Main"></span>';

/* A page at a local time. `db`: the saved documents, shared between pages. */
function page(spec, at, db = {}, opts = {}) {
    const s = setup({ html: HTML });
    s.win.__sporeTemplateName = "tpl";
    s.clock.wallStart = at - s.clock.now;
    s.calls = [];
    s.win.sporeShow = (id) => { s.calls.push("show"); s.doc.getElementById(id).removeAttribute("data-spore-hidden"); };
    s.win.sporeHide = (id) => { s.calls.push("hide"); s.doc.getElementById(id).setAttribute("data-spore-hidden", "true"); };
    const emit = s.socket.emit;
    s.failing = !!opts.failing;
    s.socket.emit = (ev, data, ...rest) => {
        const out = emit(ev, data, ...rest);
        if (ev === "set_data") { db[data.path] = plain(data.data); }
        if (ev === "get_data") {
            s.socket._recv("get_data", s.failing ? { request_id: data.request_id, error: "down" } : { request_id: data.request_id, data: db[data.path] || null });
        }
        return out;
    };
    s.win.__sporeTimers.t = Object.assign({ elementId: "t", format: "{h}:{mm}:{ss}", running: false, elapsed: 0, started_at: null }, spec);
    s.text = () => s.doc.getElementById("t").textContent;
    s.hidden = () => s.doc.getElementById("t").getAttribute("data-spore-hidden") === "true";
    s.sent = (name) => s.socket.emitted.filter((e) => e[0] === name).map((e) => plain(e[1]));
    s.win.sporeInitTimers();
    return s;
}
const local = (...a) => new Date(...a).getTime();
const SAVED = "tpl/timers/t";

/* ------------------------------------------------------------------ to a clock time or date */

test("a countdown to 19:00 runs by itself, ends once, and a later page is at zero without ending again", () => {
    const spec = { mode: "to_time", until_time: "19:00", stay_hours: 4 };
    const s = page(spec, local(2027, 0, 2, 18, 59, 0));
    assert.equal(s.text(), "0:01:00");
    s.clock.tick(59000);
    assert.equal(s.text(), "0:00:01");
    assert.equal(s.sent("timer_finished").length, 0);
    s.clock.tick(1500);
    assert.equal(s.text(), "0:00:00");
    s.clock.tick(60000);
    assert.equal(s.sent("timer_finished").length, 1);
    const late = page(spec, local(2027, 0, 2, 20, 0, 0));
    late.clock.tick(5000);
    assert.equal(late.text(), "0:00:00");
    assert.equal(late.sent("timer_finished").length, 0);
});

test("after its hours at zero the countdown goes on to the next day", () => {
    const s = page({ mode: "to_time", until_time: "19:00", stay_hours: 1, at_zero: "hide" }, local(2027, 0, 2, 19, 59, 58));
    assert.equal(s.hidden(), true);
    assert.deepEqual(s.calls, [], "hidden at once, without its exit animation");
    s.clock.tick(3000);
    assert.equal(s.hidden(), false);
    assert.deepEqual(s.calls, ["show"]);
    assert.equal(s.text(), "22:59:59");
});

test("a countdown to a date shows a text when it is over", () => {
    const s = page({ mode: "to_date", until_date: "2027-01-03", until_time: "", at_zero: "text", zero_text: "We're live!" }, local(2027, 0, 2, 23, 59, 58));
    assert.equal(s.text(), "0:00:02");
    s.clock.tick(2250);
    assert.equal(s.text(), "We're live!");
    assert.equal(s.sent("timer_finished").length, 1);
});

test("pausing holds a countdown to a clock time; starting or resetting it shows the right time again", () => {
    const s = page({ mode: "to_time", until_time: "19:00" }, local(2027, 0, 2, 18, 0, 0));
    s.win.sporeTimerPause("t");
    s.clock.tick(60000);
    assert.equal(s.text(), "1:00:00");
    s.win.sporeTimerStart("t");
    assert.equal(s.text(), "0:59:00");
    s.win.sporeTimerPause("t");
    s.clock.tick(60000);
    s.win.sporeTimerReset("t");
    assert.equal(s.text(), "0:58:00");
});

test("a countdown without a usable time shows zero and never ends", () => {
    const s = page({ mode: "to_time", until_time: "soon" }, local(2027, 0, 2, 18, 0, 0));
    s.clock.tick(86400000 / 24);
    assert.equal(s.text(), "0:00:00");
    assert.equal(s.sent("timer_finished").length, 0);
});

/* ------------------------------------------------------------------ at zero */

test("at zero: the block hides with its exit animation and comes back when it starts again", () => {
    const s = page({ mode: "count_down", start_seconds: 5, at_zero: "hide", auto_start: true }, local(2027, 0, 2, 12));
    s.clock.tick(5000);
    assert.deepEqual(s.calls, ["hide"]);
    s.win.sporeTimerStart("t");
    assert.deepEqual(s.calls, ["hide", "show"]);
    assert.equal(s.text(), "0:00:05");
});

test("at zero: a text takes the time's place until the timer is reset; an empty text shows nothing", () => {
    const s = page({ mode: "count_up", limit_seconds: 2, at_zero: "text", zero_text: "Done", auto_start: true }, local(2027, 0, 2, 12));
    s.clock.tick(2000);
    assert.equal(s.text(), "Done");
    s.win.sporeTimerReset("t");
    assert.equal(s.text(), "0:00:00");
    const e = page({ mode: "count_down", start_seconds: 1, at_zero: "text", auto_start: true }, local(2027, 0, 2, 12));
    e.clock.tick(1000);
    assert.equal(e.text(), "");
});

test("a timer without the setting stays at zero, as before", () => {
    const s = page({ mode: "count_down", start_seconds: 2, auto_start: true }, local(2027, 0, 2, 12));
    s.clock.tick(3000);
    assert.equal(s.text(), "0:00:00");
    assert.deepEqual(s.calls, []);
    assert.equal(s.sent("set_data").length, 0, "and saves nothing");
    assert.equal(s.sent("get_data").length, 0);
});

/* ------------------------------------------------------------------ remember the time */

const KEEP = { mode: "count_down", start_seconds: 600, auto_start: true, remember: true };

test("a running timer goes on at the right time after a refresh, without saving while it runs", () => {
    const db = {};
    const t0 = local(2027, 0, 2, 12);
    const a = page(KEEP, t0, db);
    a.clock.tick(60000);
    assert.equal(a.sent("set_data").length, 1);
    const b = page(KEEP, t0 + 120000, db);
    assert.equal(b.text(), "0:08:00");
    b.clock.tick(1000);
    assert.equal(b.text(), "0:07:59");
    assert.equal(b.sent("set_data").length, 0, "a second copy only reads");
});

test("a paused timer stays paused, and one that ended stays ended without its output or scene", () => {
    const db = {};
    const t0 = local(2027, 0, 2, 12);
    const a = page(KEEP, t0, db);
    a.clock.tick(30000);
    a.win.sporeTimerPause("t");
    const b = page(KEEP, t0 + 3600000, db);
    b.clock.tick(5000);
    assert.equal(b.text(), "0:09:30");
    b.win.sporeTimerStart("t");
    const c = page({ ...KEEP, at_zero: "hide" }, t0 + 9000000, db);
    c.clock.tick(5000);
    assert.equal(c.text(), "0:00:00");
    assert.equal(c.hidden(), true);
    assert.deepEqual(c.calls, []);
    assert.equal(c.sent("timer_finished").length + c.sent("obs_switch_scene").length + c.sent("set_data").length, 0);
    c.win.sporeTimerReset("t");
    assert.equal(c.text(), "0:10:00");
    assert.equal(db[SAVED].running, true);
});

test("a time set by a rule is remembered", () => {
    const db = {};
    const a = page({ ...KEEP, auto_start: false }, local(2027, 0, 2, 12), db);
    a.I.sporeFeedTargets.timer_set({}, a.doc.getElementById("t"), { value: 900 });
    assert.equal(a.text(), "0:15:00");
    assert.equal(page({ ...KEEP, auto_start: false }, local(2027, 0, 2, 13), db).text(), "0:15:00");
});

test("a saved time that can't be read: the timer starts after a moment, saves nothing, and takes the saved time once it can", () => {
    const t0 = local(2027, 0, 2, 12);
    const db = { [SAVED]: { running: true, started_at: t0 - 300000, elapsed: 0, updated_at: t0 - 300000 } };
    const s = page(KEEP, t0, db, { failing: true });
    s.clock.tick(4000);
    assert.equal(s.text(), "0:09:59");
    assert.equal(s.sent("set_data").length, 0);
    s.failing = false;
    s.clock.tick(3000);
    assert.equal(s.text(), "0:04:53");
    assert.equal(s.sent("set_data").length, 0);
});

test("a copy that was offline takes over a pause it missed, and never an older state", () => {
    const db = {};
    const t0 = local(2027, 0, 2, 12);
    const s = page(KEEP, t0, db);
    s.clock.tick(10000);
    db[SAVED] = { running: false, started_at: 0, elapsed: 100, updated_at: t0 + 9000 };
    s.socket._recv("connect");
    assert.equal(s.text(), "0:08:20");
    s.win.sporeTimerStart("t");
    db[SAVED] = { running: false, started_at: 0, elapsed: 500, updated_at: t0 + 1 };
    s.socket._recv("connect");
    assert.equal(s.text(), "0:08:20");
});
