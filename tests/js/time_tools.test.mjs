// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Spore Studio time tools (assets/default_assets/spore_studio/time_tools.js) in the real editor:
// the Clock's formats, places and language, and the Timer's countdown to a clock time or date.

import test from "node:test";
import assert from "node:assert/strict";
import { bootEditor, blankModel, prop, setValue } from "./helpers/editor_env.mjs";

async function boot(elements = []) {
    const s = await bootEditor({ template: "zz", models: { zz: blankModel("zz", { elements }) } });
    s.at = (...a) => { s.clock.wallStart = new Date(...a).getTime() - s.clock.now; };
    s.host = () => s.$("#ss-properties-host");
    s.row = (label) => prop(s.host(), label);
    s.pick = (label, value) => setValue(s.win, s.row(label).control, value, ["change"]);
    s.canvas = (el) => s.$('.ss-element[data-spore-id="' + el.id + '"]').textContent;
    s.note = () => s.host().querySelector('.ss-form-row__note[role="status"]').textContent;
    return s;
}
const values = (sel) => [...sel.querySelectorAll("option")].map((o) => o.value);

test("clock: a ready-made format is one pick, with an example; the canvas follows", async () => {
    const s = await boot();
    s.at(2027, 0, 2, 19, 5, 30);
    const el = await s.add("clock");
    const sel = s.row("Format").control;
    assert.equal(sel.value, "HH:mm:ss");
    assert.ok([...sel.querySelectorAll("option")].some((o) => o.textContent === "12 hours: 7:05 PM"));
    s.pick("Format", "{h}:mm {ampm}");
    assert.equal(el.props.format, "{h}:mm {ampm}");
    assert.equal(s.canvas(el), "7:05 PM");
    s.E.undo();
    assert.equal(s.E.selectedElement().props.format, "HH:mm:ss", "one undo step");
});

test("clock: a saved format of your own opens as Custom and keeps its text", async () => {
    const s = await boot();
    const el = await s.add("clock", 10, 10, { format: "Local {HH:mm}" });
    assert.equal(s.row("Format").control.value, "custom");
    const input = s.host().querySelector('input[aria-label="Custom format"]');
    assert.equal(input.value, "Local {HH:mm}");
    assert.equal(input.hidden, false);
    setValue(s.win, input, "{day}/{month_number} HH:mm", ["change"]);
    assert.equal(el.props.format, "{day}/{month_number} HH:mm");
});

test("clock: Custom on a ready-made format opens the box without changing the block", async () => {
    const s = await boot();
    const el = await s.add("clock");
    s.pick("Format", "custom");
    const input = s.host().querySelector('input[aria-label="Custom format"]');
    assert.equal(input.hidden, false);
    assert.equal(el.props.format, "HH:mm:ss");
});

test("clock: another place, with its offset in the list; language only for words", async () => {
    const s = await boot();
    s.at(2027, 6, 15, 12);
    const el = await s.add("clock");
    assert.equal(s.row("Place"), null);
    assert.equal(s.row("Language"), null);
    s.pick("Timezone", "named");
    assert.equal(s.E.selectedElement().props.timezone_name, "");
    s.pick("Place", "Europe/London");
    const named = s.E.selectedElement();
    assert.equal(s.canvas(named), s.win.SporeTimeCore.clockText(named.props, new s.win.Date()));
    assert.match(s.row("Place").control.querySelector('option[value="Europe/London"]').textContent, /^London \(Europe\), UTC\+01:00$/);
    assert.equal(values(s.row("Place").control)[0], "America/Los_Angeles");
    s.pick("Format", "{weekday}");
    s.pick("Language", "nl");
    assert.equal(s.canvas(s.E.selectedElement()), "donderdag");
    assert.equal(s.row("Offset (min)"), null);
    assert.ok(el);
});

test("clock: a place this browser doesn't know stays in the list", async () => {
    const s = await boot();
    await s.add("clock", 10, 10, { timezone: "named", timezone_name: "Mars/Base_One" });
    const sel = s.row("Place").control;
    assert.equal(sel.value, "Mars/Base_One");
    assert.equal(sel.options[0].textContent, "Base One (Mars), unknown");
});

test("timer: a countdown to a clock time starts with 19:00 and says when it ends", async () => {
    const s = await boot();
    s.at(2027, 0, 2, 15, 48);
    const el = await s.add("timer");
    s.pick("Mode", "to_time");
    assert.equal(el.props.until_time, "19:00");
    assert.equal(s.note(), "Counts down to today at 19:00 (in 3 h 12 min).");
    assert.equal(s.canvas(el), "03:12:00");
    for (const gone of ["Auto start", "Remember the time", "Start (seconds)"]) { assert.equal(s.row(gone), null, gone); }
    setValue(s.win, s.row("Counts down to").control, "14:00", ["change"]);
    assert.match(s.note(), /^It was today at 14:00, so the timer is at zero\. At 18:00 it starts/);
    setValue(s.win, s.row("Stay at zero for (hours)").control, "1", ["change"]);
    assert.equal(s.note(), "Counts down to tomorrow at 14:00 (in 22 h 12 min).");
    setValue(s.win, s.row("Counts down to").control, "", ["change"]);
    assert.equal(s.note(), "Type a clock time, such as 19:00.");
    s.E.undo();
    assert.equal(s.E.selectedElement().props.until_time, "19:00", "typing in a row is one step");
    s.E.undo();
    assert.equal(s.E.selectedElement().props.mode, "count_down");
});

test("timer: a countdown to a date; a typed time shows in the time box", async () => {
    const s = await boot();
    s.at(2027, 0, 2, 12);
    const el = await s.add("timer");
    s.pick("Mode", "to_date");
    assert.equal(el.props.until_date, "2027-01-09");
    assert.equal(s.canvas(el), "7d 07:00:00");
    assert.match(s.note(), /^Counts down to Saturday 9 January 2027 at 19:00 \(in 7 days 7 h\)\.$/);
    setValue(s.win, s.row("Date").control, "2027-01-01", ["change"]);
    assert.match(s.note(), /^This moment has passed \(yesterday at 19:00\)/);
    const t = await s.add("timer", 50, 50, { mode: "to_date", until_date: "2027-02-01", until_time: "7:30 pm" });
    assert.equal(s.row("Time").control.value, "19:30");
    assert.equal(t.props.until_time, "7:30 pm", "looking at it changes nothing");
});

test("timer: at zero, a text or hide; a count up only with a limit; the canvas keeps the block in view", async () => {
    const s = await boot();
    const el = await s.add("timer");
    assert.equal(s.row("At zero").control.value, "stay");
    s.pick("At zero", "text");
    setValue(s.win, s.row("Text at zero").control, "We're live!", ["change"]);
    const T = s.win.SporeTimeTools;
    assert.equal(T.timerCanvasText(el.props, 300, 0), "We're live!");
    assert.equal(T.timerCanvasText({ ...el.props, at_zero: "hide" }, 300, 0), "00:00");
    s.pick("Mode", "count_up");
    assert.equal(s.row("At the limit"), null);
    setValue(s.win, s.row("Limit (seconds)").control, "60", ["change"]);
    assert.equal(s.row("At the limit").control.value, "text");
});

test("timer: Remember the time is off until you turn it on", async () => {
    const s = await boot();
    const el = await s.add("timer");
    assert.equal(el.props.remember, false);
    const box = s.row("Remember the time").control;
    box.checked = true;
    setValue(s.win, box, "on", ["change"]);
    assert.equal(el.props.remember, true);
});

test("timer summaries for the closed Content section", async () => {
    const T = (await boot()).win.SporeTimeTools;
    assert.equal(T.timerSummary({ mode: "to_time", until_time: "19:00" }), "Count down to 19:00");
    assert.equal(T.timerSummary({ mode: "to_date", until_date: "" }), "Count down to a date");
    assert.equal(T.timerSummary({ mode: "count_down" }), "");
});

/* ------------------------------------------------------------------ subathon timer */

test("subathon: says how to start it, and runs on the canvas without touching the template", async () => {
    const s = await boot();
    const el = await s.add("subathon_timer");
    const note = () => s.host().querySelector(".ss-subathon-note").textContent;
    assert.match(note(), /stands still until you start it: press Start in Mycelian's Source Controls/);
    const press = (label) => s.host().querySelector('button[aria-label="' + label + ' on the canvas"]').click();
    const before = JSON.stringify(s.E.state.model);
    assert.ok(s.canvas(el).includes("1:00:00"));
    press("Start");
    s.clock.tick(5250);
    assert.ok(s.canvas(el).includes("0:59:55"), s.canvas(el));
    press("Pause");
    s.clock.tick(5000);
    assert.ok(s.canvas(el).includes("0:59:55"));
    press("Reset");
    assert.ok(s.canvas(el).includes("1:00:00"));
    assert.equal(JSON.stringify(s.E.state.model), before);
    el.props.subathon_autostart = true;
    s.select(el.id);
    assert.match(note(), /starts by itself the first time/);
});

test("subathon: the canvas writes the time like the overlay", async () => {
    const T = (await boot()).win.SporeTimeTools;
    assert.equal(T.subathonText({ initial_s: 90061, time_format: "{d}d {hours_in_day}:{mm}:{ss}" }), "1d 01:01:01");
    assert.equal(T.subathonText({ initial_s: 3700, time_format: "{m}:{ss}" }), "61:40");
    assert.equal(T.subathonText({ initial_s: 90, time_format: "{s}" }), "90");
    assert.equal(T.subathonText({ initial_s: 10, ended_text: "Done" }, 11), "Done");
    assert.equal(T.subathonText({ initial_s: 0 }), "0:00:00");
});
