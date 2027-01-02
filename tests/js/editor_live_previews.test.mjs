// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// assets/default_assets/spore_studio/editor.js: the canvas draws basic and live blocks the way the
// overlay does (formatting tags, cleared texts, counter limits, UTC clocks, cam frames), and QR
// codes hold any letter.

import test from "node:test";
import assert from "node:assert/strict";
import { makeWindow, loadScript, run } from "./helpers/env.mjs";
import { bootEditor, blankModel } from "./helpers/editor_env.mjs";

const boot = () => bootEditor({ template: "zz", models: { zz: blankModel("zz") } });
const node = (s, el) => s.$('.ss-element[data-spore-id="' + el.id + '"]');
async function drawn(s, type, props, over = {}) {
    const el = await s.add(type);
    Object.assign(el.props, props);
    Object.assign(el, over);
    s.E.renderStage();
    return node(s, el);
}

test("text and marquee: formatting tags work on the canvas, the rest shows as typed", async () => {
    const s = await boot();
    const text = await drawn(s, "text", { text: "<b>Hi</b> <3 [[you]] <script>" });
    assert.match(text.innerHTML, /<b>Hi<\/b> &lt;3 <span class="spore-accent">you<\/span> &lt;script&gt;/);
    const marquee = await drawn(s, "marquee", { text: "<u>News</u> & <div>", gap: 120 });
    assert.equal(marquee.querySelector(".spore-marquee-text").innerHTML, "<u>News</u> &amp; &lt;div&gt;");
    assert.equal(marquee.style.getPropertyValue("--spore-marquee-gap"), "120px");
    const counter = await drawn(s, "counter", {}, { counter: { counter_id: "c", format: "<b>{value}</b>", initial_value: 3 } });
    assert.match(counter.textContent, /<b>3<\/b>/, "a counter has no formatting");
});

test("an emptied marquee keeps a dimmed stand-in", async () => {
    const s = await boot();
    const empty = await drawn(s, "marquee", { text: "" });
    const line = empty.querySelector(".spore-marquee-text");
    assert.equal(line.textContent, "Scrolling text");
    assert.equal(line.style.opacity, "0.4");
});

test("counter preview fills every token and keeps to its limits", async () => {
    const { E } = await boot();
    assert.equal(E.formatCounterPreview({ initial_value: 15, max: 10, min: 0 }, "{value} of {max}, {value}!"), "10 of 10, 10!");
    assert.equal(E.formatCounterPreview({ initial_value: -5, min: 0 }, "{value} {min} {min}"), "0 0 0");
    assert.equal(E.formatCounterPreview({ initial_value: 4, max: "" }, "{value}{max}"), "4");
});

test("UTC clocks read the UTC hours", async () => {
    const { E } = await boot();
    const at = new Date(Date.UTC(2027, 10, 7, 5, 30, 9));
    at.getHours = at.getMinutes = () => 77;  // whatever this computer's own zone says
    assert.equal(E.formatClockTime({ props: { format: "HH:mm:ss", timezone: "utc" } }, at), "05:30:09");
    assert.equal(E.formatClockTime({ props: { format: "HH:mm", timezone: "offset", timezone_offset_minutes: "90" } }, new Date(Date.UTC(2027, 10, 7, 5, 30, 9))), "07:00");
});

test("cam frames stay where they are put and keep round corners with a gradient", async () => {
    const s = await boot();
    const frame = await drawn(s, "cam_frame", { frame_style: "gradient", frame_radius: 30 });
    assert.notEqual(frame.style.position, "relative");
    const ring = frame.firstElementChild;
    assert.match(ring.style.cssText, /border-radius:\s*30px/);
    assert.ok(!ring.style.borderImage);
});

test("poll and prediction: a cleared background is see-through, cleared texts stay away", async () => {
    const s = await boot();
    for (const type of ["poll", "prediction"]) {
        const n = await drawn(s, type, { background_color: "" });
        assert.ok(!/15, ?23, ?42/.test(n.style.background || ""), type);
    }
    const poll = await s.add("poll");
    delete poll.props.background_color;
    s.E.renderStage();
    assert.match(node(s, poll).style.background, /15, ?23, ?42/, "never set: the default panel");
    const pred = await s.add("prediction");
    Object.assign(pred.props, { won_text: "", locked_text: "" });
    const host = s.doc.createElement("div");
    for (const status of ["locked", "resolved"]) {
        s.E.paintPredictionPreview(host, pred, { data: { status, prediction_id: "p", outcomes: [{ id: "a", name: "A", winner: true }] } });
        assert.equal(host.querySelector(".spore-pred-chip").textContent, "");
    }
});

test("prediction preview: the time bar runs from the start of the prediction", async () => {
    const { E, win } = await boot();
    const now = win.Date.now() / 1000;
    const pct = E.predictionPreviewTimerPct({ skew: 0, data: { status: "active", prediction_id: "p", outcomes: [{ id: "a" }], started_at: now - 90, locks_at: now + 30 } });
    assert.ok(Math.abs(pct - 25) < 3, String(pct));
});

test("poll preview: winner only shows every option when nobody voted", async () => {
    const s = await boot();
    const poll = await s.add("poll");
    Object.assign(poll.props, { winner_mode: "winner_only" });
    const host = s.doc.createElement("div");
    Object.defineProperty(host, "clientHeight", { value: 400 });
    s.E.paintPollPreview(host, poll, { page: 0, data: { status: "ended", options: [{ name: "A", votes: 0 }, { name: "B", votes: 0 }] } });
    assert.equal(host.querySelectorAll(".spore-poll-option").length, 2);
});

test("now playing has no Text color: its title and artist have their own", async () => {
    const s = await boot();
    const el = await s.add("now_playing");
    s.select(el.id);
    const keys = s.E.PROPS_SCHEMA ? s.E.PROPS_SCHEMA.now_playing.map((f) => f.key) : [];
    if (keys.length) { assert.ok(!keys.includes("color") && keys.includes("title_color")); }
    assert.ok(!/Text color/.test(s.$("#ss-pane-properties").textContent));
});

test("QR codes hold UTF-8 text", () => {
    const win = makeWindow();
    loadScript(win, "assets/default_assets/spore_studio/qrcode.js", { expose: false });
    const bytes = run(win, "Array.from(qrcode.stringToBytes('añ日😀'))");
    assert.deepEqual(Array.from(bytes), [...Buffer.from("añ日😀", "utf8")]);
});
