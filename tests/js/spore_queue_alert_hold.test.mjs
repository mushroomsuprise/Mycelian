// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// templates/_boilerplates/queue_alert.html: how long a queued alert holds the overlay.
// The payload's duration wins when it is a positive number. 0, "0", "", null or a missing
// duration means "not set" (the server's coerce_duration_seconds and the main alerts overlay
// read it that way), so the template's own Duration applies, then 5 seconds.
// The page's main script runs against the real alert_queue.js with a fake socket.

import test from "node:test";
import assert from "node:assert/strict";
import { makeWindow, loadScript, makeIo, readSource, run } from "./helpers/env.mjs";

const BOILERPLATE = "templates/_boilerplates/queue_alert.html";
const ROUTE = "my_queue_tpl";

function mainScript(templateDuration) {
    const html = readSource(BOILERPLATE);
    const start = html.indexOf("<script>", html.indexOf('<div id="sporeRoot"'));
    const end = html.indexOf("</script>", start);
    assert.ok(start >= 0 && end > start, "main script found");
    const src = html.slice(start + "<script>".length, end);
    assert.ok(src.includes("{{ Duration | default(5, true) | tojson }}"), "Duration placeholder present");
    // What the overlay server renders: the setting, or the default when it is not set.
    const rendered = templateDuration === undefined ? "5" : String(templateDuration);
    return src.split("{{ Duration | default(5, true) | tojson }}").join(rendered).split("__TEMPLATE_NAME__").join(ROUTE);
}

function overlay(templateDuration) {
    const win = makeWindow({ url: "http://127.0.0.1:5000/" + ROUTE });
    win.document.body.innerHTML = '<div id="sporeRoot" data-mycelian-template="' + ROUTE + '"></div>';
    loadScript(win, "assets/default_assets/alert_queue.js", { expose: false });
    const socket = makeIo()("http://x");
    win.MycelianOverlay.connect = () => socket;
    run(win, mainScript(templateDuration));
    return { win, socket, clock: win.__clock };
}

function sends(socket, name) {
    return socket.emitted.filter((e) => e[0] === name).map((e) => e[1]);
}

/* Play one alert this overlay holds the queue for; return when it sent alert_complete (ms). */
function holdMs(templateDuration, payload) {
    const { socket, clock } = overlay(templateDuration);
    socket._recv("next_alert", Object.assign({ queue_seq: 7, queue_holders: ["alerts", ROUTE] }, payload));
    for (let t = 0; t <= 20000; t += 50) {
        if (sends(socket, "alert_complete").length) { return { ms: clock.now, socket }; }
        clock.tick(50);
    }
    return { ms: null, socket };
}

for (const [label, payload] of [
    ["duration 0", { duration: 0 }],
    ['duration "0"', { duration: "0" }],
    ['duration ""', { duration: "" }],
    ["duration null", { duration: null }],
    ["no duration", {}],
    ["negative duration", { duration: -3 }],
    ["text duration", { duration: "soon" }],
]) {
    test(`${label} holds for the template Duration`, () => {
        const { ms, socket } = holdMs(8, payload);
        assert.equal(ms, 8000);
        const started = sends(socket, "alert_started");
        assert.equal(started.length, 1);
        assert.equal(started[0].duration_ms, 8000);
        assert.equal(started[0].queue_seq, 7);
    });
}

test("a positive duration is honoured (number or text)", () => {
    assert.equal(holdMs(8, { duration: 3 }).ms, 3000);
    assert.equal(holdMs(8, { duration: "2.5" }).ms, 2500);
    assert.equal(holdMs(8, { duration: 12 }).ms, 12000);
    assert.equal(holdMs(8, { duration: 3 }).socket.emitted.find((e) => e[0] === "alert_started")[1].duration_ms, 3000);
});

test("without a usable template Duration it falls back to 5 seconds", () => {
    assert.equal(holdMs(0, { duration: 0 }).ms, 5000);
    assert.equal(holdMs(undefined, { duration: "" }).ms, 5000);
});

test("a spectator overlay keeps a duration-0 alert active for the template Duration", () => {
    const { win, socket, clock } = overlay(8);
    socket._recv("next_alert", { queue_seq: 9, queue_holders: ["alerts"], duration: 0 });
    clock.tick(4000);
    assert.equal(win.alertActive, true, "still playing after 4 s");
    assert.equal(sends(socket, "alert_complete").length, 0, "spectators never complete");
    assert.equal(sends(socket, "alert_started").length, 0, "spectators never report a start");
    clock.tick(4000);
    assert.equal(win.alertActive, false, "done after 8 s");
});

test("skipping a duration-0 alert hides what it revealed", () => {
    const { win, socket, clock } = overlay(8);
    const root = win.document.getElementById("sporeRoot");
    root.innerHTML = '<div id="banner" class="spore-element" data-spore-hidden="true"></div>';
    win.sporeApplyBindings = (eventName) => { if (eventName === "next_alert") { win.sporeShow("banner"); } };
    socket._recv("next_alert", { queue_seq: 11, queue_holders: ["alerts"], duration: 0 });
    clock.tick(500);
    const banner = win.document.getElementById("banner");
    assert.equal(banner.hasAttribute("data-spore-hidden"), false, "shown by the alert");
    socket._recv("alerts_skip_alert", { queue_seq: 11 });
    assert.equal(banner.getAttribute("data-spore-hidden"), "true", "the skip hides it");
});

test("an Audio block with no file (or a file that failed) doesn't hold the queue", () => {
    const { win, socket, clock } = overlay(2);
    const root = win.document.getElementById("sporeRoot");
    root.innerHTML = '<audio id="empty"></audio><audio id="broken"></audio>';
    // play() on an element with no source: it stays "not paused" but never plays.
    Object.assign(win.document.getElementById("empty"), { paused: false, ended: false, currentSrc: "", readyState: 0, networkState: 3 });
    Object.assign(win.document.getElementById("broken"), { paused: false, ended: false, currentSrc: "http://x/gone.mp3",
        readyState: 0, networkState: 3, error: { code: 4 } });
    socket._recv("next_alert", { queue_seq: 21, queue_holders: ["alerts", ROUTE] });
    clock.tick(2200);
    assert.equal(sends(socket, "alert_complete").length, 1, "the queue moves on after the hold");
});

test("a sound that is really playing still holds the queue until it ends", () => {
    const { win, socket, clock } = overlay(2);
    const root = win.document.getElementById("sporeRoot");
    root.innerHTML = '<audio id="snd"></audio>';
    const snd = win.document.getElementById("snd");
    Object.assign(snd, { paused: false, ended: false, currentSrc: "http://x/ding.mp3", readyState: 4, networkState: 2, currentTime: 1 });
    socket._recv("next_alert", { queue_seq: 22, queue_holders: ["alerts", ROUTE] });
    clock.tick(3000);
    assert.equal(sends(socket, "alert_complete").length, 0, "held while the sound plays");
    snd.paused = true;
    snd.ended = true;
    clock.tick(200);
    assert.equal(sends(socket, "alert_complete").length, 1);
});
