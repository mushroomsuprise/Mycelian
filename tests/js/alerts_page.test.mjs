// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// templates/alerts.html as a page: the queue handshake, sounds, exit timing and saved settings.

import test from "node:test";
import assert from "node:assert/strict";
import { readSource, run } from "./helpers/env.mjs";
import { openPage } from "./helpers/overlay_runner.mjs";

const SETTINGS = Object.fromEntries(
    JSON.parse(readSource("templates/template_configs/alerts.json")).elements.map((e) => [e.id, e.value]));

function open(changes = {}) { return openPage(readSource("templates/alerts.html"), { ...SETTINGS, ...changes }); }

async function pass(page, ms) {
    for (let t = 0; t < ms; t += 50) { page.clock.tick(50); for (let i = 0; i < 6; i++) { await Promise.resolve(); } }
}

function next(page, seq, alert) {
    page.socket._recv("next_alert", { queue_seq: seq, queue_holders: ["parity"], username: "ann", duration: 3, ...alert });
}

const BITS = { alert_type: "bit", amt_cheered: 50 };
const completed = (page, seq) => page.socket.emitted.some((e) => e[0] === "alert_complete" && e[1].queue_seq === seq);

for (const [label, first] of [
    ["a tied alert", { alert_type: "bit", amt_cheered: 100, hold_queue_only: true }],
    ["a silent channel point alert", { alert_type: "point", alert_name: "Hydrate", point_title: "Hydrate" }],
    ["a normal alert", BITS],
]) {
    test(`the alert after a skipped one completes: ${label}`, async () => {
        const page = open();
        next(page, 1, first);
        await pass(page, 1000);
        page.socket._recv("alerts_skip_alert", { queue_seq: 1 });
        await pass(page, 200);
        assert.ok(completed(page, 1));
        page.socket._recv("alert_complete_ack", { queue_seq: 1 });
        next(page, 2, BITS);
        await pass(page, 20000);
        assert.ok(completed(page, 2));
    });
}

const OWN = { single_audio_dir: "/assets/alerts/bits", single_audio_name: "cheer.mp3" };
const RANDOM = "/assets/alerts/r";

async function sound(alert, files = null, roll = 0.99) {
    const page = open();
    page.win.__alert = alert;
    page.win.__file = files;
    run(page.win, `Math.random = () => ${roll}; getRandomAudioFromFolder = async (d) => window.__file && d + "/" + window.__file;
        window.__got = "pending"; resolveAlertAudioSource(window.__alert).then((r) => { window.__got = r; });`);
    await pass(page, 300);
    return page.win.__got;
}

test("random sounds fall back to the alert's own sound", async () => {
    const own = "/assets/alerts/bits/cheer.mp3";
    for (const random of [
        { randomized_chance: 0, randomized_dir: RANDOM },
        { randomized_chance: 30, randomized_dir: "" },
        { randomized_chance: 100, randomized_dir: RANDOM }, // the folder is empty or gone
        { randomized_chance: 1, randomized_dir: RANDOM },
        { randomized_chance: 0, randomized_extra: true, randomized_extra_chance: 5, randomized_extra_dir: "/assets/x" },
    ]) {
        assert.equal(await sound({ ...OWN, randomized: true, ...random }), own, JSON.stringify(random));
    }
});

test("random sounds still play when they are picked", async () => {
    const random = { randomized: true, randomized_chance: 50, randomized_dir: RANDOM };
    assert.equal(await sound({ ...OWN, ...random }, "a.mp3", 0.1), `${RANDOM}/a.mp3`);
    assert.equal(await sound({ ...random, randomized_chance: 0 }, "a.mp3"), `${RANDOM}/a.mp3`); // no own sound
    assert.equal(await sound({ ...OWN, randomized: false }), "/assets/alerts/bits/cheer.mp3");
    assert.equal(await sound({ randomized: false }), null);
});

test("file names with # and ? load", async () => {
    assert.equal(await sound({ ...OWN, single_audio_name: "Airhorn #1?.mp3" }), "/assets/alerts/bits/Airhorn %231%3F.mp3");
    const page = open();
    next(page, 1, { ...BITS, gif_dir: "/assets/alerts", gif_name: "party #2.gif" });
    await pass(page, 300);
    assert.match(page.doc.getElementById("alertGif").src, /\/assets\/alerts\/party %232\.gif$|party%20%232\.gif$/);
});

test("an exit delay moves the end of the alert, so the exit animation is seen", async () => {
    const page = open({ GifAnimationOut: "fadeOut", GifAnimationOutDuration: 1, GifAnimationOutDelay: 1.5 });
    next(page, 1, { ...BITS, duration: 6, gif_dir: "/assets/alerts", gif_name: "a.gif" });
    const display = page.doc.getElementById("alertDisplay");
    const gif = page.doc.getElementById("alertGif");
    let started = null;
    let hidden = null;
    for (let t = 0; t < 12000 && hidden === null; t += 50) {
        await pass(page, 50);
        if (started === null && gif.classList.contains("gif-animate-out")) { started = t; }
        if (t > 500 && display.style.display === "none") { hidden = t; }
    }
    assert.ok(started !== null && hidden - started >= 950, `exit at ${started}, hidden at ${hidden}`);
});

async function save(page, changes, rev = "r2") {
    const answer = (settings) => ({ elements: Object.entries(settings).map(([id, value]) => ({ id, value })) });
    page.win.fetch = (url) => Promise.resolve({
        ok: true, status: 200, json: () => Promise.resolve(/alerts/.test(url) ? answer({ ...SETTINGS, ...changes }) : {}) });
    page.socket._recv("template_config_updated", { template: "alerts", config_rev: rev });
    await pass(page, 100);
}

function openSaved() {
    const page = open();
    page.reloads = [];
    page.win.MycelianOverlay.reloadWhenIdle = (key) => page.reloads.push(key);
    return page;
}

test("turning an alert type off works at once, without a reload", async () => {
    const page = openSaved();
    await save(page, {}, "r1");
    await save(page, { EnableRaidAlerts: false, TextBit: "new text", DelayBetweenAlerts: 9 });
    assert.deepEqual(page.reloads, []);
    next(page, 1, { alert_type: "raid", raider_count: 9 });
    await pass(page, 500);
    assert.ok(completed(page, 1));
    assert.notEqual(page.doc.getElementById("alertDisplay").style.display, "block");
    run(page.win, "window.__delay = delayBetweenAlertsSec;");
    assert.equal(page.win.__delay, 9);
});

test("a setting that is built into the page reloads it once", async () => {
    const page = openSaved();
    await save(page, {}, "r1");
    await save(page, { GifAnimationOutDelay: 4 });
    assert.deepEqual(page.reloads, ["config:r2"]);
});

async function doneAfter(page, seq, limit) {
    for (let t = 0; t <= limit; t += 100) {
        if (completed(page, seq)) { return t; }
        await pass(page, 100);
    }
    return null;
}

for (const [label, settings, alert] of [
    ["a follow", {}, { alert_type: "follow" }],
    ["a type that is turned off here", { EnableRaidAlerts: false }, { alert_type: "raid", raider_count: 4 }],
    ["a type that is turned on here", {}, { alert_type: "raid", raider_count: 4 }],
]) {
    test(`an alert shown by another overlay holds the queue for its duration: ${label}`, async () => {
        const page = open(settings);
        next(page, 1, { ...alert, hold_queue_only: true, tied_template: "boo" });
        const done = await doneAfter(page, 1, 9000);
        assert.ok(done >= 3000 && done < 6000, `completed after ${done}`);
        assert.notEqual(page.doc.getElementById("alertDisplay").style.display, "block");
    });
}

test("the same alert sent again doesn't start over, a new one does", async () => {
    const page = open();
    run(page.win, "window.__shows = 0; const realShow = showAlert; showAlert = (a) => { window.__shows++; return realShow(a); };");
    const playing = () => page.socket.emitted.filter((e) => e[0] === "alert_playing").length;
    next(page, 1, { ...BITS, alert_id: "A1" });
    await pass(page, 1000);
    const before = playing();
    next(page, 1, { ...BITS, alert_id: "A1" });
    await pass(page, 200);
    assert.equal(page.win.__shows, 1);
    assert.equal(playing(), before + 1, "it tells the app that it still plays");
    assert.ok(await doneAfter(page, 1, 20000) !== null);
    next(page, 2, { ...BITS, alert_id: "A2" });
    await pass(page, 200);
    assert.equal(page.win.__shows, 2);
});

const SPEECH = { ...BITS, tts_enabled: true };
function speechPage(speakingFor) {
    const page = open();
    page.win.__speakingFor = speakingFor;
    run(page.win, `window.SpeechSynthesisUtterance = function (t) { this.text = t; }; SpeechSynthesisUtterance = window.SpeechSynthesisUtterance;
        window.__cancels = 0;
        window.speechSynthesis = { speaking: false, pending: false, getVoices: () => [], cancel() { window.__cancels++; this.speaking = false; },
            speak(u) { if (!window.__speakingFor) { return; } this.speaking = true; u.onstart && u.onstart();
                if (window.__speakingFor > 0) { setTimeout(() => { this.speaking = false; u.onend && u.onend(); }, window.__speakingFor); } } };
        speechSynthesis = window.speechSynthesis;`);
    return page;
}

test("speech that never starts doesn't hold the alert for minutes", async () => {
    const page = speechPage(0);
    next(page, 1, { ...SPEECH, tts_text: "hello", message: "hello" });
    const done = await doneAfter(page, 1, 60000);
    assert.ok(done !== null && done < 15000, `completed after ${done}`);
});

test("a long text is spoken to its end", async () => {
    const text = "word ".repeat(80);
    const page = speechPage(60000);
    next(page, 1, { ...SPEECH, tts_text: text, message: text });
    await pass(page, 59000);
    assert.ok(!completed(page, 1));
    const done = await doneAfter(page, 1, 30000);
    assert.ok(done !== null && done < 10000, `completed ${done} ms later`);
});

test("speech that claims to go on forever ends at twice its expected length", async () => {
    const page = speechPage(-1);
    next(page, 1, { ...SPEECH, tts_text: "hello", message: "hello" });
    const done = await doneAfter(page, 1, 60000);
    assert.ok(done >= 10000 && done < 20000, `completed after ${done}`);
});
