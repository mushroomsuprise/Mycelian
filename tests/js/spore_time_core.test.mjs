// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Spore Studio time core (assets/default_assets/spore_studio/spore_time_core.js): clock text,
// named time zones, countdowns to a clock time or date and the timer's format.

import test from "node:test";
import assert from "node:assert/strict";
import { makeWindow, loadScript, plain } from "./helpers/env.mjs";

const win = makeWindow();
loadScript(win, "assets/default_assets/spore_studio/spore_time_core.js", { expose: false });
const C = win.SporeTimeCore;
const utc = (...a) => new win.Date(win.Date.UTC(...a));
const local = (...a) => new win.Date(...a).getTime();

/* What the clock did before it had more than HH, mm and ss. */
const old = (fmt, d) => fmt.split("HH").join(String(d.getHours()).padStart(2, "0"))
    .split("mm").join(String(d.getMinutes()).padStart(2, "0")).split("ss").join(String(d.getSeconds()).padStart(2, "0"));

test("clock: saved formats with HH, mm and ss read as they always did", () => {
    const d = new win.Date(2027, 0, 2, 7, 5, 9);
    for (const f of ["HH:mm:ss", "HH:mm", "ss", "Local {HH:mm}", "HHmm", "It is HH o'clock", "class ss mmm HHH", "h:m a", "{x}", "[[HH]]:mm"]) {
        assert.equal(C.clockText({ format: f }, d), old(f, d), f);
    }
    assert.equal(C.clockText({}, d), "07:05:09");
    assert.equal(C.clockText(null, d), "07:05:09");
});

test("clock: 12 hours, AM and PM, weekday and date", () => {
    const at = (h, m, f) => C.clockText({ format: f, timezone: "utc", language: "en-US" }, utc(2027, 0, 2, h, m, 4));
    assert.equal(at(0, 5, "{h}:mm {ampm}"), "12:05 AM");
    assert.equal(at(12, 5, "{h}:mm {ampm}"), "12:05 PM");
    assert.equal(at(19, 5, "{hh}:mm:ss {ampm}"), "07:05:04 PM");
    assert.equal(at(9, 0, "{weekday} {weekday_short} {day} {month} {month_short} {month_number} {year}"), "Saturday Sat 2 January Jan 1 2027");
    assert.equal(at(9, 0, "{date}"), "January 2, 2027");
    assert.equal(at(9, 0, "{date_short}"), "01/02/2027");
});

test("clock: other languages; a name with mm or ss in it is not a token; an unknown language falls back", () => {
    const d = utc(2027, 5, 1, 9, 30, 0);
    const text = (language, format) => C.clockText({ format, timezone: "utc", language }, d);
    assert.equal(text("nl", "{weekday} {day} {month}"), "dinsdag 1 juni");
    assert.equal(text("de", "{weekday} HH:mm"), "Dienstag 09:30");
    assert.match(text("fi", "{weekday}"), /tiistai/);
    assert.ok(text("not a language!", "{month}").length > 0);
});

test("clock: a named zone follows its own summer time, whatever this computer's zone", () => {
    const at = (zone, d) => C.clockText({ format: "HH:mm {day}", timezone: "named", timezone_name: zone }, d);
    assert.equal(at("Europe/London", utc(2027, 0, 15, 12)), "12:00 15");
    assert.equal(at("Europe/London", utc(2027, 6, 15, 12)), "13:00 15");
    assert.equal(at("America/New_York", utc(2027, 0, 15, 3)), "22:00 14");
    assert.equal(at("America/New_York", utc(2027, 2, 14, 6, 59)), "01:59 14");
    assert.equal(at("America/New_York", utc(2027, 2, 14, 7, 0)), "03:00 14");
    assert.equal(at("Asia/Kolkata", utc(2027, 0, 15, 18, 30)), "00:00 16", "midnight is 00, not 24");
});

test("clock: an unknown zone shows this computer's time; odd names never reach the browser", () => {
    const d = new win.Date(2027, 0, 2, 7, 5, 9);
    for (const name of ["Mars/Base", "", null, "<b>", "x".repeat(99)]) {
        assert.equal(C.zoneOk(name), false, String(name));
        assert.equal(C.clockText({ format: "HH:mm", timezone: "named", timezone_name: name }, d), "07:05");
    }
    assert.equal(C.zoneOk("Europe/Paris"), true);
});

test("clock: UTC and UTC + offset", () => {
    const d = utc(2027, 10, 7, 5, 30, 1);
    assert.equal(C.clockText({ format: "HH:mm:ss", timezone: "utc" }, d), "05:30:01");
    assert.equal(C.clockText({ format: "HH:mm", timezone: "offset", timezone_offset_minutes: "90" }, d), "07:00");
    assert.equal(C.clockText({ format: "HH:mm", timezone: "offset" }, d), "05:30");
});

test("parseTime and parseDay read what people type, and refuse the rest", () => {
    const times = { "19:00": 1140, "7:30 pm": 1170, "7pm": 1140, "12 am": 0, "12:15PM": 735, "00:00": 0, "9.05": 545, "19:00:00": 1140, " 8:00 a.m. ": 480 };
    for (const [t, want] of Object.entries(times)) { assert.equal(C.parseTime(t), want, t); }
    for (const t of ["", null, undefined, "19", "25:00", "12:60", "13 pm", "0 am", "soon", "7:3"]) { assert.equal(C.parseTime(t), null, String(t)); }
    assert.deepEqual(plain(C.parseDay("2027-03-01")), [2027, 3, 1]);
    for (const t of ["", null, "2027-02-30", "2027-13-01", "1-3-2027", "tomorrow"]) { assert.equal(C.parseDay(t), null, String(t)); }
});

test("target: the next time on this computer, at zero for some hours, then the next day", () => {
    const spec = { mode: "to_time", until_time: "19:00", stay_hours: 4 };
    const t19 = local(2027, 0, 2, 19);
    assert.equal(C.target(spec, local(2027, 0, 2, 15)), t19);
    assert.equal(C.target(spec, t19), t19, "over at 19:00");
    assert.equal(C.target(spec, local(2027, 0, 2, 22, 59)), t19, "a refresh at 22:59 is still over");
    assert.equal(C.target(spec, local(2027, 0, 2, 23)), local(2027, 0, 3, 19));
    assert.equal(C.target({ ...spec, stay_hours: 0 }, t19), local(2027, 0, 3, 19));
    assert.equal(C.target({ ...spec, stay_hours: "" }, local(2027, 0, 2, 22)), t19, "4 hours when not set");
    assert.equal(C.target({ ...spec, until_time: "23:30" }, local(2027, 0, 3, 0, 30)), local(2027, 0, 2, 23, 30), "past midnight");
    assert.equal(C.target({ ...spec, until_time: "later" }, t19), null);
});

test("target: a date, with or without a time", () => {
    const spec = { mode: "to_date", until_date: "2027-03-01", until_time: "20:15" };
    assert.equal(C.target(spec, 0), local(2027, 2, 1, 20, 15));
    assert.equal(C.target({ ...spec, until_time: "" }, 0), local(2027, 2, 1));
    assert.equal(C.target(spec, local(2030, 0, 1)), local(2027, 2, 1, 20, 15), "a passed date stays passed");
    assert.equal(C.target({ mode: "to_date" }, 0), null);
    assert.equal(C.target({ mode: "count_down", until_time: "19:00" }, 0), null);
    assert.equal(C.target(null, 0), null);
    assert.equal(C.isTarget("to_time") && C.isTarget("to_date") && !C.isTarget("count_up"), true);
});

test("secondsLeft counts whole seconds up, and never goes below 0", () => {
    assert.equal(C.secondsLeft(10000, 9001), 1);
    assert.equal(C.secondsLeft(10000, 10000), 0);
    assert.equal(C.secondsLeft(10000, 99000), 0);
    assert.equal(C.secondsLeft(null, 5), 0);
});

test("timerText: every token; hours, minutes and days that aren't in the format count on", () => {
    const t = (f, s) => C.timerText(f, s);
    assert.equal(t("{time}|{hh}|{h}|{mm}|{m}|{ss}|{s}|{total}", 3725), "01:02:05|01|1|02|2|05|5|3725");
    assert.equal(t("", 65), "01:05");
    assert.equal(t("{mm}:{ss}", 5400), "90:00");
    assert.equal(t("{ss}", 75), "75");
    assert.equal(t("{d}d {hours_in_day}:{mm}:{ss}", 2 * 86400 + 3 * 3600 + 61), "2d 03:01:01");
    assert.equal(t("{d}d {m}m", 86400 + 7260), "1d 121m");
    assert.equal(t("{d} {s}", 86400 + 61), "1 61");
    assert.equal(t("{mm}:{ss}", -4), "00:00");
    assert.equal(t("{x} {time}", 1), "{x} 00:00:01");
});
