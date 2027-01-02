// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// What a saved Spore Studio overlay does while alerts play and time passes: skips, "Show for",
// audio fades, videos, counters that are still being read, timers, pulses, ticking numbers and
// the prize wheel. The queue / instant shell and the data runtime run together in one window, as
// on a compiled page.

import test from "node:test";
import assert from "node:assert/strict";
import { makeWindow, loadScript, makeIo, readSource, run, plain } from "./helpers/env.mjs";
import { setupRuntime, RUNTIME, FEED_CORE } from "./helpers/spore_runtime.mjs";

const ROUTE = "my_tpl";

function shellScript(kind) {
    const html = readSource("templates/_boilerplates/" + kind + "_alert.html");
    const start = html.indexOf("<script>", html.indexOf('<div id="sporeRoot"')) + "<script>".length;
    return html.slice(start, html.indexOf("</script>", start))
        .split("{{ Duration | default(5, true) | tojson }}").join("5").split("__TEMPLATE_NAME__").join(ROUTE);
}

/* A page with these blocks and rules. Videos and sounds are elements that remember what they do. */
function page(kind, body, feeds = [], before = null) {
    const win = makeWindow({ url: "http://127.0.0.1:5000/" + ROUTE });
    if (before) { before(win); }
    win.document.body.innerHTML = '<div id="sporeRoot" data-mycelian-template="' + ROUTE + '">' + body + "</div>";
    win.document.querySelectorAll("video, audio").forEach((m) => {
        Object.assign(m, {
            paused: true, ended: false, volume: 1, currentTime: 0, readyState: 4, currentSrc: "x", error: null, plays: 0,
            autoplay: m.hasAttribute("autoplay"), loop: m.hasAttribute("loop"), muted: m.hasAttribute("muted"),
            play() {
                if (win.refuseSound && !m.muted) { return Promise.reject(Object.assign(new Error("click first"), { name: "NotAllowedError" })); }
                const was = m.paused;
                m.paused = false; m.ended = false; m.plays += 1;
                if (was) { m.dispatchEvent(new win.Event("play")); }
                return Promise.resolve();
            },
            pause() { m.paused = true; },
        });
        if (m.autoplay) { m.play().catch(() => {}); } // what the browser does on load
    });
    loadScript(win, "assets/default_assets/alert_queue.js", { expose: false });
    const socket = makeIo()("http://x");
    socket.connected = true;
    win.socket = socket;
    win.MycelianOverlay.connect = () => socket;
    run(win, shellScript(kind));
    loadScript(win, FEED_CORE, { expose: false });
    const { internals: I } = loadScript(win, RUNTIME);
    win.__sporeAlertSystem = kind;
    win.__sporeFeedAlertHook = true;
    win.__sporeFeedsCompiled = true;
    win.__sporeFeeds = feeds.map((f, i) => Object.assign({ id: "f" + i, v: 2, enabled: true, filters: {}, value: {}, timing: {} }, f));
    win.sporeApplyBindings = (name, data) => I.sporeFeedAlert(name, data);
    I.sporeInitWidgets();
    const $ = (id) => win.document.getElementById(id);
    return { win, I, socket, clock: win.__clock, $, hidden: (id) => $(id).getAttribute("data-spore-hidden") === "true" };
}

let seq = 100;
function alertEvent(p, data = {}) {
    seq += 1;
    p.socket._recv("next_alert", Object.assign({ queue_seq: seq, queue_holders: ["alerts"], alert_type: "follow", username: "Ann", duration: 5 }, data));
    return seq;
}
function skip(p, at) { p.socket._recv("alerts_skip_alert", { queue_seq: at }); }
const onAlert = (elementId, actions) => ({ elementId, source: { kind: "event", events: ["next_alert"] }, actions });

/* ------------------------------------------------------------------ skip */

test("a skip cancels what the alert still had planned and puts back what it hid", () => {
    const p = page("queue", '<div id="card" class="spore-element" data-spore-hidden="true"></div><div id="cam" class="spore-element"></div><div id="late" class="spore-element" data-spore-hidden="true"></div>', [
        onAlert("card", [{ target: "show_for", options: { seconds: 4 } }]),
        onAlert("cam", [{ target: "hide" }, { target: "show", delay_ms: 3000 }]),
        onAlert("late", [{ target: "show", delay_ms: 2000 }]),
    ]);
    const at = alertEvent(p);
    p.clock.tick(500);
    assert.deepEqual([p.hidden("card"), p.hidden("cam"), p.hidden("late")], [false, true, true]);
    skip(p, at);
    assert.deepEqual([p.hidden("card"), p.hidden("cam"), p.hidden("late")], [true, false, true], "at once");
    p.clock.tick(10000);
    assert.deepEqual([p.hidden("card"), p.hidden("cam"), p.hidden("late")], [true, false, true], "and nothing comes later");
});

test("a skipped alert still counts and puts a text back, without its sounds and pictures", () => {
    const p = page("queue", '<div id="n" class="spore-element"></div><div id="t" class="spore-element">Idle</div>', [
        onAlert("n", [{ target: "counter_adjust", delay_ms: 2000, options: { counter_id: "c", operation: "increment" }, amount: "fixed", fixed: 1 }]),
        onAlert("t", [{ target: "set_text", text: "Thanks {username}" }, { target: "flash_class", delay_ms: 1000 }, { target: "set_text", text: "Idle", delay_ms: 3000 }]),
    ]);
    p.win.__sporeCounterMeta.c = { elementId: "n", initial_value: 0 };
    p.win.__sporeCounters.c = 0;
    const at = alertEvent(p);
    p.clock.tick(200);
    assert.equal(p.$("t").textContent, "Thanks Ann");
    skip(p, at);
    assert.equal(p.$("t").textContent, "Idle");
    assert.ok(!p.$("t").classList.contains("sporePop"));
    assert.equal(p.win.__sporeCounters.c, 1);
    p.clock.tick(5000);
    assert.equal(p.win.__sporeCounters.c, 1, "once");
});

/* ------------------------------------------------------------------ media */

test("a looping video or sound doesn't hold the queue, and a skip leaves a background loop on", () => {
    const p = page("queue", '<div id="v" class="spore-element"><video id="bg" class="spore-video-visual" autoplay loop></video></div><audio id="a" loop></audio>');
    alertEvent(p, { queue_holders: [ROUTE], duration: 2 });
    p.$("a").play();
    p.clock.tick(2500);
    assert.ok(p.socket.emitted.some((e) => e[0] === "alert_complete"));
    skip(p, alertEvent(p));
    assert.equal(p.$("bg").paused, false);
});

test("an automatic video waits for its block, starts from the top each time and stops with it", () => {
    const p = page("instant", '<div id="v" class="spore-element" data-spore-hidden="true"><video id="clip" class="spore-video-visual" autoplay></video></div>');
    const clip = p.$("clip");
    assert.equal(clip.paused, true, "not while it is hidden");
    clip.currentTime = 3;
    p.win.sporeShow("v", null);
    assert.deepEqual([clip.paused, clip.currentTime], [false, 0]);
    clip.currentTime = 7;
    p.win.sporeHide("v", null);
    assert.equal(clip.paused, true);
    p.win.sporeShow("v", null);
    assert.deepEqual([clip.paused, clip.currentTime], [false, 0]);
});

test("Play on a Video block plays its picture, not only its sound", () => {
    const p = page("instant", '<div id="v" class="spore-element"><video id="clip" class="spore-video-visual"></video></div>',
        [{ elementId: "v", source: { kind: "event", events: ["go"] }, actions: [{ target: "play_media" }] }]);
    p.$("clip").currentTime = 4;
    p.socket._recv("go", {});
    assert.deepEqual([p.$("clip").paused, p.$("clip").currentTime, p.$("clip").plays], [false, 0, 1]);
});

test("a sound that plays again during its own fade-out stays at full volume", () => {
    for (const kind of ["queue", "instant"]) {
        const p = page(kind, '<audio id="a" class="spore-element" data-spore-audio-volume="0.8" data-spore-audio-fade-out="1000"></audio>');
        const a = p.$("a");
        p.win.sporePlayMediaAudio("a", {});
        assert.equal(a.volume, 0.8);
        p.win.sporeHide("a", null);
        p.clock.tick(500);
        assert.ok(a.volume < 0.6, "fading");
        p.win.sporePlayMediaAudio("a", {});
        p.clock.tick(3000);
        assert.deepEqual([a.paused, a.volume], [false, 0.8], kind);
        p.win.sporeHide("a", null);
        p.clock.tick(500);
        p.win.sporeHide("a", null);
        p.clock.tick(3000);
        assert.deepEqual([a.paused, a.volume], [true, 0.8], "a second hide doesn't keep the turned down volume");
    }
});

/* ------------------------------------------------------------------ show, hide, animations */

test("the newest show or hide wins over the end of an earlier Show for", () => {
    const go = (name, actions) => ({ elementId: "b", source: { kind: "event", events: [name] }, actions });
    const p = page("instant", '<div id="b" class="spore-element" data-spore-hidden="true"></div>', [
        go("timed", [{ target: "show_for", options: { seconds: 3 } }]), go("stay", [{ target: "show" }]), go("flip", [{ target: "toggle" }]),
    ]);
    p.socket._recv("timed", {});
    p.clock.tick(1000);
    p.socket._recv("stay", {});
    p.clock.tick(5000);
    assert.equal(p.hidden("b"), false, "Show stays");
    p.socket._recv("timed", {});
    p.socket._recv("flip", {});
    p.socket._recv("flip", {});
    p.clock.tick(5000);
    assert.equal(p.hidden("b"), false, "so does a toggle");
    p.socket._recv("timed", {});
    p.I.sporeDispatchControlAction("element_show", { element_id: "b" });
    p.clock.tick(5000);
    assert.equal(p.hidden("b"), false, "and the Show button in Source Controls");
});

test("an entrance that is replaced by an exit doesn't cut the exit short", () => {
    const p = page("instant", '<div id="b" class="spore-element" data-spore-hidden="true" data-spore-anim-in="fade" data-spore-anim-in-ms="1000" data-spore-anim-out="slideIn" data-spore-anim-out-ms="1000"></div>');
    p.win.sporeShow("b", null);
    p.clock.tick(600);
    p.win.sporeHide("b", null);
    assert.ok(!p.$("b").classList.contains("spore-anim-fade-in"), "one animation at a time");
    p.clock.tick(600);
    assert.ok(p.$("b").classList.contains("spore-anim-slideout"), "still leaving");
    assert.equal(p.$("b").style.animationDuration, "1s");
    p.clock.tick(600);
    assert.equal(p.hidden("b"), true);
});

test("animations keep a block's own opacity and turn", () => {
    const p = page("instant", '<div id="b" class="spore-element" style="opacity: 0.3" data-spore-hidden="true" data-spore-anim-in="bounce"></div>',
        [{ elementId: "b", source: { kind: "event", events: ["turn"] }, actions: [{ target: "set_transform", options: { rotate_deg: 15 } }] }]);
    p.win.sporeShow("b", null);
    assert.equal(p.$("b").style.getPropertyValue("--spore-op"), "0.3");
    p.$("b").style.opacity = "0.9"; // halfway through: not the block's own
    p.win.sporeMarkOwnOpacity(p.$("b"));
    assert.equal(p.$("b").style.getPropertyValue("--spore-op"), "0.3");
    p.socket._recv("turn", {});
    assert.equal(p.$("b").style.transform, "rotate(15deg)");
    assert.equal(p.$("b").style.getPropertyValue("--spore-tf"), "rotate(15deg)");
});

test("a counter picture with Crossfade is shown, hidden and animated as one block", () => {
    const p = page("instant", '<img id="pic" class="spore-element" src="a.png" data-spore-hidden="true" data-spore-anim-in="fade">');
    const host = p.I.sporeEnsureCounterImageHost(p.$("pic"));
    assert.equal(p.$("pic"), host);
    assert.equal(host.querySelector("img").style.objectFit, "fill", "stretched to its block like any picture");
    assert.equal(p.I.sporeCounterImageAltLayer(host, host.querySelector("img")).style.objectFit, "fill");
    assert.equal(p.hidden("pic"), true);
    p.win.sporeShow("pic", null);
    assert.equal(p.hidden("pic"), false);
    assert.equal(host.querySelector("img").hasAttribute("data-spore-hidden"), false);
    assert.ok(host.classList.contains("spore-anim-fade-in"));
});

/* ------------------------------------------------------------------ runtime only: counters */

function savedCounters(s, ids) {
    for (const id of ids) {
        s.win.__sporeCounterMeta[id] = { elementId: id, format: "{value}", initial_value: 0, persist: true, database_path: "t/counters" };
        s.win.__sporeCounters[id] = 0;
    }
}

test("a counter that counts while an earlier one is still being read keeps its saved number", () => {
    const s = setupRuntime({ html: '<span id="a"></span><span id="b"></span>' });
    savedCounters(s, ["a", "b"]);
    const sent = (ev) => s.socket.emitted.filter((e) => e[0] === ev);
    const answer = () => s.socket._recv("get_data", { request_id: sent("get_data").at(-1)[1].request_id, path: "t/counters", a: 1, b: 40 });
    s.I.sporeCounterHydrate("a");
    s.I.sporeCounterAdjust("b", "increment", { kind: "fixed", value: 2 });
    assert.equal(sent("update_data").length, 0, "nothing saved over the number that isn't read yet");
    answer();
    s.I.sporeCounterHydrate("b");
    answer();
    assert.equal(s.win.__sporeCounters.b, 42);
});

test("a goal isn't reached again while the saved numbers of its bar are still coming in", () => {
    const s = setupRuntime({ html: '<span id="now"></span><span id="top"></span><div id="bar"></div>' });
    savedCounters(s, ["top", "now"]);
    s.win.__sporeProgressBars = [{ elementId: "bar", counter_id: "now", max_counter_id: "top", max_kind: "counter" }];
    const asked = () => s.socket.emitted.filter((e) => e[0] === "get_data");
    const answer = (doc) => s.socket._recv("get_data", Object.assign({ request_id: asked().at(-1)[1].request_id, path: "t/counters" }, doc));
    s.win.__sporeCounters.now = 0;
    s.I.sporeUpdateProgressBars(null);
    s.I.sporeCounterHydrate("top");
    answer({ top: 20, now: 150 });
    s.I.sporeCounterHydrate("now");
    answer({ top: 20, now: 150 });
    const goals = () => s.socket.emitted.filter((e) => e[0] === "goal_reached").length;
    assert.equal(goals(), 0, "it was reached before the reload");
    s.I.sporeCounterAdjust("now", "set", { kind: "fixed", value: 5 });
    s.I.sporeCounterAdjust("now", "increment", { kind: "fixed", value: 30 });
    assert.equal(goals(), 1);
});

test("decimals add up without leftovers", () => {
    const s = setupRuntime({ html: '<span id="a"></span>' });
    s.win.__sporeCounterMeta.a = { elementId: "a", initial_value: 0 };
    s.win.__sporeCounters.a = 0.1;
    s.I.sporeCounterAdjust("a", "increment", { kind: "fixed", value: 0.2 });
    assert.equal(s.win.__sporeCounters.a, 0.3);
    assert.equal(s.socket.emitted.find((e) => e[0] === "counter_changed")[1].delta, 0.2);
});

test("a counter at its limit doesn't animate again", () => {
    const s = setupRuntime({ html: '<span id="a"></span>' });
    s.win.__sporeCounterMeta.a = { elementId: "a", initial_value: 5, max: 5, value_animation: { enabled: true, type: "bounce" } };
    s.win.__sporeCounters.a = 5;
    s.I.sporeCounterRender("a");
    s.doc.getElementById("a").className = "";
    s.I.sporeCounterAdjust("a", "increment", { kind: "fixed", value: 1 });
    assert.equal(s.doc.getElementById("a").className, "");
});

test("Continuous pulse runs from the start and the animation for a new value plays over it", () => {
    const s = setupRuntime({ html: '<span id="a"></span>' });
    s.win.__sporeCounterMeta.a = { elementId: "a", initial_value: 1, value_animation: { enabled: true, type: "bounce", pulse: true, duration_ms: 400 } };
    s.win.__sporeCounters.a = 1;
    s.I.sporeInitWidgets();
    const el = s.doc.getElementById("a");
    assert.ok(el.classList.contains("spore-value-pulse"));
    assert.equal(el.style.getPropertyValue("--spore-va-dur"), "0.4s");
    s.I.sporePlayValueAnimation("a", s.win.__sporeCounterMeta.a.value_animation);
    assert.ok(el.classList.contains("spore-value-bounce") && el.classList.contains("spore-value-pulse"));
    s.clock.tick(300);
    s.I.sporePlayValueAnimation("a", s.win.__sporeCounterMeta.a.value_animation);
    s.clock.tick(200);
    assert.ok(el.classList.contains("spore-value-bounce"), "the end of the first one doesn't cut the second short");
    s.clock.tick(300);
    assert.equal(el.className, "spore-value-pulse");
});

test("the number in a rule's own text ticks up inside that text", () => {
    const s = setupRuntime({ html: '<span id="d"></span>' });
    const spec = { elementId: "d", value_animation: { enabled: true, type: "tick_up", duration_ms: 160, easing: "linear" } };
    s.win.__sporeDataDisplays = [spec];
    s.win.__sporeDisplayLastRendered.d = 0;
    s.I.sporeApplyDataDisplay(0, 100, "Ann cheered 100 bits");
    s.clock.tick(16);
    s.clock.tick(80);
    assert.equal(s.doc.getElementById("d").textContent, "Ann cheered 50 bits");
    s.clock.tick(200);
    assert.equal(s.doc.getElementById("d").textContent, "Ann cheered 100 bits");
});

/* ------------------------------------------------------------------ timers */

test("Start on a finished timer starts it from the top; a live value doesn't", () => {
    const s = setupRuntime({ html: '<span id="t"></span>' });
    s.win.__sporeTimers.t = { elementId: "t", mode: "count_down", duration_seconds: 3, format: "{mm}:{ss}" };
    s.I.sporeTimerStart("t");
    s.clock.tick(5000);
    assert.equal(s.win.__sporeTimers.t.running, false);
    const el = s.doc.getElementById("t");
    s.I.sporeFeedTargets.timer_start({ source: { kind: "value" } }, el, {}, {}, {});
    assert.equal(s.win.__sporeTimers.t.running, false);
    s.I.sporeFeedTargets.timer_start({ source: { kind: "alert" } }, el, {}, {}, {});
    assert.equal(s.win.__sporeTimers.t.running, true);
    assert.equal(el.textContent, "00:03");
});

test("time that doesn't fit the format isn't dropped", () => {
    const { I } = setupRuntime();
    const at = (format, secs) => I.sporeFormatTimerElapsed({ mode: "count_up", format }, secs);
    assert.equal(at("{mm}:{ss}", 5400), "90:00");
    assert.equal(at("{ss}", 90), "90");
    assert.equal(at("{h}:{mm}:{ss}", 5400), "1:30:00");
    assert.equal(I.sporeSubathonFormat("{mm}:{ss}", 5400000), "90:00");
    assert.equal(I.sporeSubathonFormat("{s}", 5400000), "5400");
    assert.equal(I.sporeSubathonFormat("{d} {hours_in_day}:{mm}", 90000000), "1 01:00");
});

/* ------------------------------------------------------------------ failed reads */

test("a leaderboard keeps its list and credits try again when a read fails", () => {
    const s = setupRuntime({ html: '<div id="lb"><div class="spore-lb-rows"></div></div><div id="cr"><div class="spore-credits-reel"></div></div>' });
    const asked = () => s.socket.emitted.filter((e) => e[0] === "get_data");
    const answer = (extra) => s.socket._recv("get_data", Object.assign({ request_id: asked().at(-1)[1].request_id }, extra));
    const lb = s.doc.getElementById("lb");
    s.I.sporeLeaderboardRefresh(lb);
    answer({ data: [{ username: "Ann", value: 3 }] });
    const html = lb.innerHTML;
    assert.match(html, /Ann/);
    s.I.sporeLeaderboardRefresh(lb);
    answer({ error: "The data couldn't be read." });
    assert.equal(lb.innerHTML, html);
    const before = asked().length;
    s.I.sporeCreditsRoll(s.doc.getElementById("cr"));
    answer({ error: "The data couldn't be read." });
    s.clock.tick(5000);
    assert.equal(asked().length, before + 2, "read again after 5 seconds");
});

/* ------------------------------------------------------------------ outputs and wheel */

test("a scene switch or result from before a long disconnect isn't sent afterwards", () => {
    const s = setupRuntime({ html: "", connected: false });
    s.I.sporeSendSoon("obs_switch_scene", { scene: "Old" });
    s.clock.tick(60000);
    s.I.sporeSendSoon("obs_switch_scene", { scene: "New" });
    s.socket.connect();
    assert.deepEqual(plain(s.socket.emitted.filter((e) => e[0] === "obs_switch_scene")), [["obs_switch_scene", { scene: "New" }]]);
});

test("rules that answer each other stop after a few rounds", () => {
    const s = setupRuntime({ html: '<span id="a"></span>' });
    s.win.__sporeCounterMeta.a = { elementId: "a", initial_value: 0 };
    s.win.__sporeCounters.a = 0;
    s.win.__sporeFeeds = [{ id: "f", v: 2, enabled: true, elementId: "a", filters: {}, value: {}, timing: {},
        source: { kind: "template_output", template_output: { template: "t", event: "counter_changed", match: {} } },
        actions: [{ target: "counter_adjust", amount: "fixed", fixed: 1, options: { counter_id: "a", operation: "increment" } }] }];
    s.win.__sporeTemplateName = "t";
    const emit = s.socket.emit;
    s.socket.emit = (ev, data) => { emit(ev, data); if (ev === "counter_changed") { s.socket._recv("template_output", { event: ev, template: "t", data }); } };
    s.I.sporeInitFeeds();
    s.I.sporeCounterAdjust("a", "increment", { kind: "fixed", value: 1 });
    assert.ok(s.win.__sporeCounters.a >= 2 && s.win.__sporeCounters.a < 20, String(s.win.__sporeCounters.a));
});

const WHEEL = '<div id="w" data-spore-type="wheel" data-spore-wheel-ms="200" data-spore-wheel-click="off" data-spore-wheel-segments=\'[{"label":"A"},{"label":"B"},{"label":"C"}]\'><div class="spore-wheel-rotor"></div></div>';

test("every copy of a wheel lands where Mycelian says", () => {
    const answer = { index: 2, offset: 0.5, turns: 0.5, spin: "s1" };
    const spin = (wheelPick, wait) => {
        const s = setupRuntime({ html: WHEEL, wheelPick, random: 0 });
        s.win.__sporeTemplateName = "t";
        s.win.sporeWheelSpin("w", {});
        s.clock.tick(wait);
        return s;
    };
    const a = spin(() => answer, 400), b = spin(() => answer, 400);
    for (const s of [a, b]) {
        const out = s.socket.emitted.find((e) => e[0] === "wheel_result")[1];
        assert.deepEqual([out.label, out.spin], ["C", "s1"]);
    }
    assert.equal(a.doc.getElementById("w").getAttribute("data-spore-wheel-rot"), b.doc.getElementById("w").getAttribute("data-spore-wheel-rot"));
    assert.deepEqual(plain(a.socket.emitted.find((e) => e[0] === "wheel_pick")[1]), { template: "t", element_id: "w", segments: 3, index: -1, vary: true, last: -1 });
    const alone = spin(false, 1000);
    assert.equal(alone.socket.emitted.find((e) => e[0] === "wheel_result")[1].label, "A", "no answer: it spins anyway");
});

test("a wheel with chances: the draw and the landing follow them", () => {
    const html = WHEEL.replace('{"label":"B"}', '{"label":"B","chance":8}');
    const spin = (random, wheelPick) => {
        const s = setupRuntime({ html, wheelPick, random });
        s.doc.getElementById("w").setAttribute("data-spore-wheel-last", "1");
        s.win.sporeWheelSpin("w", {});
        s.clock.tick(1000);
        return [s.socket.emitted.find((e) => e[0] === "wheel_result")[1].label, s];
    };
    // A is 0 to 36 degrees, B 36 to 324, C 324 to 360. B may win twice in a row.
    assert.deepEqual([0.05, 0.15, 0.85, 0.95].map((r) => spin(r, false)[0]), ["A", "B", "B", "C"]);
    const [label, s] = spin(0, () => ({ index: 2, offset: 0.5, turns: 0 }));
    assert.equal(label, "C");
    assert.equal(Number(s.doc.getElementById("w").getAttribute("data-spore-wheel-rot")) % 360, 18, "the middle of C is under the pointer");
    assert.deepEqual(plain(s.socket.emitted.find((e) => e[0] === "wheel_pick")[1]).chances, [1, 8, 1]);
});

/* ------------------------------------------------------------------ random spot */

test("a random spot is a place on the canvas, also in a container and while hidden", () => {
    const s = setupRuntime({ random: 1, html: '<div id="sporeRoot"><div id="box" class="spore-element"><div id="a" class="spore-element" data-spore-hidden="true" style="left: 0px; top: 0px; width: 200px; height: 100px"></div></div></div>' });
    const size = (id, o) => { for (const [k, v] of Object.entries(o)) { Object.defineProperty(s.doc.getElementById(id), k, { value: v, configurable: true }); } };
    const root = s.doc.getElementById("sporeRoot");
    size("sporeRoot", { offsetWidth: 1920, offsetHeight: 1080 });
    size("box", { offsetWidth: 400, offsetHeight: 300, offsetLeft: 500, offsetTop: 100, clientLeft: 2, clientTop: 2, offsetParent: root });
    size("a", { offsetWidth: 0, offsetHeight: 0 });
    s.doc.getElementById("box").style.overflow = "visible";
    const a = s.doc.getElementById("a");
    s.I.sporeFeedTargets.randomize_position({}, a, {}, {}, {});
    assert.deepEqual([a.style.left, a.style.top], [1920 - 200 - 502 + "px", 1080 - 100 - 102 + "px"]);
    s.doc.getElementById("box").style.overflow = "hidden";
    s.I.sporeFeedTargets.randomize_position({}, a, {}, {}, {});
    assert.deepEqual([a.style.left, a.style.top], ["200px", "200px"], "a container that clips keeps it inside");
});

/* ------------------------------------------------------------------ sound that plays by itself, a video's own sound */

const near = (got, want, what) => assert.ok(Math.abs(got - want) < 0.06, (what || "") + " " + got + " ~ " + want);

test("music starts by itself with its volume and fade, isn't part of an alert and stays on after a skip", () => {
    for (const kind of ["queue", "instant"]) {
        const p = page(kind, '<audio id="m" class="spore-element" data-spore-audio-auto="true" loop data-spore-audio-volume="0.4" data-spore-audio-fade-in="1000"></audio>',
            [onAlert("m", [{ target: "play_media" }])]);
        const m = p.$("m");
        assert.deepEqual([m.paused, m.volume], [false, 0], kind);
        p.clock.tick(500);
        near(m.volume, 0.2);
        p.clock.tick(600);
        assert.equal(m.volume, 0.4);
        if (kind === "queue") {
            skip(p, alertEvent(p));
            assert.equal(m.paused, false);
            p.socket._recv("disconnect");
            assert.equal(m.paused, false, "an overlay that reconnects keeps its music");
        }
    }
});

test("a sound that plays once at the start doesn't hold the queue; played by a rule it does", () => {
    const p = page("queue", '<audio id="m" class="spore-element" data-spore-audio-auto="true"></audio>', [onAlert("m", [{ target: "play_media" }])]);
    p.win.__sporeFeeds[0].enabled = false;
    const done = () => new Set(p.socket.emitted.filter((e) => e[0] === "alert_complete").map((e) => e[1].queue_seq)).size;
    alertEvent(p, { queue_holders: [ROUTE], duration: 2 });
    p.clock.tick(2500);
    assert.equal(done(), 1);
    p.win.__sporeFeeds[0].enabled = true;
    alertEvent(p, { queue_holders: [ROUTE], duration: 2 });
    p.clock.tick(2500);
    assert.equal(done(), 1, "the alert waits for its sound");
    p.$("m").ended = true;
    p.clock.tick(200);
    assert.equal(done(), 2);
});

test("music in a hidden block starts when the block is shown and stops with it", () => {
    const p = page("instant", '<div id="box" class="spore-element" data-spore-hidden="true"><audio id="other"></audio><audio id="m" data-spore-audio-auto="true" loop></audio></div>');
    const m = p.$("m");
    assert.equal(m.paused, true);
    p.win.sporeShow("box", null);
    assert.equal(m.paused, false);
    p.win.sporeShow("box", null);
    assert.equal(m.plays, 1, "already playing: goes on");
    p.win.sporeHide("box", null);
    assert.equal(m.paused, true);
});

test("a browser that refuses sound: it starts with the first click, without an error", async () => {
    const p = page("instant", '<audio id="m" class="spore-element" data-spore-audio-auto="true" loop></audio><div id="v" class="spore-element"><video id="clip" class="spore-video-visual" autoplay></video></div>',
        [], (win) => { win.refuseSound = true; });
    await new Promise((r) => setImmediate(r));
    assert.deepEqual([p.$("m").paused, p.$("clip").paused], [true, true]);
    const key = () => p.win.document.body.dispatchEvent(new p.win.Event("keydown", { bubbles: true }));
    key();
    await new Promise((r) => setImmediate(r));
    assert.equal(p.$("m").paused, true, "refused again: still waiting");
    p.win.refuseSound = false;
    key();
    assert.deepEqual([p.$("m").paused, p.$("clip").paused], [false, false]);
});

test("a browser that starts a video and pauses it again: it goes on with the first click; a later pause stays", async () => {
    const p = page("instant", '<div id="v" class="spore-element"><video id="clip" class="spore-video-visual" autoplay data-spore-audio-volume="0.5"></video></div>');
    const clip = p.$("clip");
    const pause = () => { clip.pause(); clip.dispatchEvent(new p.win.Event("pause")); };
    const press = () => p.win.document.body.dispatchEvent(new p.win.Event("pointerdown", { bubbles: true }));
    pause();
    press();
    assert.equal(clip.paused, false);
    p.clock.tick(5000);
    pause();
    press();
    assert.equal(clip.paused, true);
});

test("a video that plays once from the start goes on when the overlay connects or an alert is skipped; one of an alert stops", () => {
    for (const kind of ["queue", "instant"]) {
        const p = page(kind, '<div id="v" class="spore-element"><video id="intro" class="spore-video-visual" autoplay muted></video></div><div id="a" class="spore-element" data-spore-hidden="true"><video id="clip" class="spore-video-visual" autoplay muted></video></div>',
            [onAlert("a", [{ target: "show_for", options: { seconds: 5 } }])]);
        const at = alertEvent(p);
        p.clock.tick(200);
        if (kind === "queue") { assert.equal(p.$("clip").paused, false); }
        skip(p, at);
        p.socket._recv("disconnect");
        assert.equal(p.$("intro").paused, false, kind);
        if (kind === "queue") { assert.equal(p.$("clip").paused, true); }
    }
});

test("a video's own sound: volume, fade in, and a fade out before its block hides", () => {
    for (const kind of ["queue", "instant"]) {
        const p = page(kind, '<div id="v" class="spore-element" data-spore-hidden="true"><video id="clip" class="spore-video-visual" autoplay data-spore-audio-volume="0.5" data-spore-audio-fade-in="400" data-spore-audio-fade-out="1000"></video></div>');
        const clip = p.$("clip");
        p.win.sporeShow("v", null);
        assert.equal(clip.volume, 0);
        p.clock.tick(500);
        assert.equal(clip.volume, 0.5);
        p.win.sporeHide("v", null);
        p.clock.tick(500);
        near(clip.volume, 0.25, kind);
        assert.equal(p.hidden("v"), false, "still fading");
        // shown again meanwhile: stays, with its sound
        p.win.sporeShow("v", null);
        p.clock.tick(2000);
        assert.deepEqual([p.hidden("v"), clip.paused, clip.volume], [false, false, 0.5]);
        p.win.sporeHide("v", null);
        p.clock.tick(1100);
        assert.deepEqual([p.hidden("v"), clip.paused], [true, true]);
    }
});

test("a video without these settings keeps its volume, and a muted one doesn't wait for a fade", () => {
    const p = page("instant", '<div id="v" class="spore-element"><video id="clip" class="spore-video-visual" autoplay></video></div>' +
        '<div id="w" class="spore-element"><video id="quiet" class="spore-video-visual" autoplay muted data-spore-audio-volume="1" data-spore-audio-fade-out="1000"></video></div>');
    p.$("clip").volume = 0.33;
    p.$("clip").pause();
    p.$("clip").play();
    assert.equal(p.$("clip").volume, 0.33);
    p.win.sporeHide("w", null);
    assert.equal(p.hidden("w"), true);
});

test("Play with a volume of its own counts for the video's sound too; Stop fades out and leaves the block", () => {
    const p = page("instant", '<div id="v" class="spore-element"><video id="clip" class="spore-video-visual" data-spore-audio-volume="0.8" data-spore-audio-fade-out="1000"></video><audio id="extra"></audio></div>',
        [{ elementId: "v", source: { kind: "event", events: ["go"] }, actions: [{ target: "play_media", options: { volume: 0.2 } }] },
            { elementId: "v", source: { kind: "event", events: ["stop"] }, actions: [{ target: "stop_media" }] }]);
    const clip = p.$("clip");
    p.socket._recv("go", {});
    assert.deepEqual([clip.paused, clip.volume], [false, 0.2]);
    p.socket._recv("stop", {});
    p.clock.tick(500);
    near(clip.volume, 0.1);
    p.clock.tick(600);
    assert.deepEqual([clip.paused, clip.volume, p.$("extra").paused, p.hidden("v")], [true, 0.8, true, false]);
});

test("another file for music that plays goes on playing", () => {
    const p = page("instant", '<audio id="m" class="spore-element" data-spore-audio-auto="true" loop><source src="a.mp3"></audio>',
        [{ elementId: "m", source: { kind: "event", events: ["go"] }, actions: [{ target: "set_src", text: "b.mp3" }] }]);
    const m = p.$("m");
    m.load = () => { m.paused = true; };
    p.socket._recv("go", {});
    assert.equal(m.querySelector("source").getAttribute("src"), "b.mp3");
    assert.equal(m.paused, false);
});
